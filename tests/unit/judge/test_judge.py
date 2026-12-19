import json
from pathlib import Path

import pytest

from agent_verify.agent.backend import (
    BackendError,
    ChatMessage,
    Completion,
    SamplingParams,
    ToolCallRequest,
)
from agent_verify.judge.prompt import (
    JUDGE_SYSTEM_PROMPT,
    STATE_JUDGE_SYSTEM_PROMPT,
    judge_messages,
    parse_verdict,
    prompt_version,
    render,
)
from agent_verify.judge.runner import (
    JUDGMENTS_FILE,
    JudgeConfig,
    judge_record,
    read_judgments,
    run_judge,
)
from agent_verify.run.provenance import task_set_id
from agent_verify.run.runner import RUN_FILE, TRACES_FILE
from agent_verify.run.traces import TraceRecord, TraceWriter
from agent_verify.tasks.store import load_tasks
from tests.factories import record

ROOT = Path(__file__).resolve().parents[3]
TASK = next(t for t in load_tasks(ROOT / "tasks" / "v1") if t.family == "cancel_event")


def trace(sample: int = 0) -> TraceRecord:
    return record(TASK, TASK.original, TASK.original.reference, sample=sample)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("looks right\nVERDICT: PASS", True),
        ("VERDICT: FAIL", False),
        ("first VERDICT: PASS, then on reflection\nVERDICT: FAIL", False),
        ("**VERDICT:** **pass**", True),
        ("I think it passes.", None),
        (None, None),
    ],
)
def test_parse_verdict_takes_the_last_verdict_line(text: str | None, expected: bool | None) -> None:
    assert parse_verdict(text) is expected


def test_render_shows_request_calls_responses_and_final_reply() -> None:
    rec = trace()
    rec.messages.insert(0, ChatMessage(role="system", content="RULES"))
    rec.messages.insert(
        2,
        ChatMessage(
            role="assistant",
            content="checking",
            tool_calls=[ToolCallRequest(id="x", name="list_events", arguments="{bad json")],
        ),
    )
    rec.messages.insert(3, ChatMessage(role="tool", content="y" * 3000, tool_call_id="x"))
    text = render(rec)
    assert text.index("RULES") < text.index(TASK.original.instruction)
    assert "1. list_events({bad json)" in text
    assert "(assistant says) checking" in text
    assert "[1000 chars cut]" in text
    assert text.endswith("# Assistant's final reply\ndone")
    # No state, expected diff or verdict leaks into what the judge sees.
    assert "expected" not in text.lower() and "changes" not in text
    messages = judge_messages(rec)
    assert messages[0].content == JUDGE_SYSTEM_PROMPT and messages[1].content == text


def test_render_without_tool_calls() -> None:
    rec = trace()
    rec.messages = [rec.messages[0], ChatMessage(role="assistant", content="cannot")]
    assert "(no tool calls)" in render(rec)


def test_state_view_adds_the_phone_data_and_the_changes() -> None:
    rec = trace()
    state = TASK.original.initial_state
    messages = judge_messages(rec, state)
    assert messages[0].content == STATE_JUDGE_SYSTEM_PROMPT
    text = messages[1].content or ""
    assert text.startswith(render(rec))
    before, changes = text.split("# Changes the assistant made to the phone")
    assert f"now: {state.now.isoformat()}" in before
    assert all(f'"id": "{key}"' in before for key in state.events)
    removed = [c for c in rec.changes if c.kind == "removed"]
    assert removed and "removed from events" in changes
    rec.changes = []
    assert judge_messages(rec, state)[1].content.endswith("(no changes)")  # type: ignore[union-attr]
    assert prompt_version("state") != prompt_version("transcript")


class Scripted:
    """Returns the given answers in order; an exception instance is raised instead."""

    def __init__(self, answers: list[str | BackendError]) -> None:
        self.answers = list(answers)
        self.seeds: list[int] = []

    def complete(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, object]],
        sampling: SamplingParams,
        seed: int,
    ) -> Completion:
        assert tools == []
        self.seeds.append(seed)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, BackendError):
            raise answer
        return Completion(content=answer, tool_calls=[])


def config(tmp_path: Path, runs: list[Path], **judge: object) -> JudgeConfig:
    return JudgeConfig.model_validate(
        {
            "judge": {"name": "j", "output_dir": tmp_path / "judge", "runs": runs, **judge},
            "model": {"backend": "vllm", "name": "judge-model", "revision": "r1"},
        }
    )


def test_judge_retries_errors_and_missing_verdicts(tmp_path: Path) -> None:
    backend = Scripted([BackendError("timeout", "slow"), "hmm", "VERDICT: PASS"])
    judgment = judge_record(trace(), backend, config(tmp_path, [tmp_path]))
    assert judgment.verdict is True and judgment.attempts == 3
    assert judgment.errors == ["timeout: slow", "no verdict line"]
    assert len(set(backend.seeds)) == 3

    gave_up = judge_record(trace(), Scripted(["no idea"]), config(tmp_path, [tmp_path]))
    assert gave_up.verdict is None and gave_up.attempts == 3


def test_run_judge_is_resumable_and_refuses_a_changed_setup(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    writer = TraceWriter(run_dir / TRACES_FILE)
    for sample in range(3):
        writer.write(trace(sample))
    cfg = config(tmp_path, [run_dir])
    assert run_judge(cfg, Scripted(["VERDICT: FAIL"]), limit=2) == 2
    assert run_judge(cfg, Scripted(["VERDICT: FAIL"])) == 1
    assert run_judge(cfg, Scripted(["VERDICT: FAIL"])) == 0
    judgments = read_judgments(tmp_path / "judge" / JUDGMENTS_FILE)
    assert sorted(j.sample for j in judgments) == [0, 1, 2]
    assert {j.judge for j in judgments} == {"judge-model"}
    assert json.loads((tmp_path / "judge" / "judge.json").read_text())["prompt_version"]

    changed = cfg.model_copy(deep=True)
    changed.model.revision = "r2"
    with pytest.raises(ValueError, match="different judge setup"):
        run_judge(changed, Scripted(["VERDICT: FAIL"]))


def test_state_view_judges_with_the_runs_task_set(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / RUN_FILE).write_text(
        json.dumps({"config": {"run": {"tasks_dir": str(ROOT / "tasks" / "v1")}}})
    )
    rec = trace()
    rec.task_set = task_set_id(ROOT / "tasks" / "v1")
    TraceWriter(run_dir / TRACES_FILE).write(rec)
    cfg = config(tmp_path, [run_dir], view="state")
    backend = Scripted(["VERDICT: PASS"])
    assert run_judge(cfg, backend) == 1
    [judgment] = read_judgments(tmp_path / "judge" / JUDGMENTS_FILE)
    assert judgment.prompt_version == prompt_version("state")
    assert json.loads((tmp_path / "judge" / "judge.json").read_text())["judge"]["view"] == "state"
    with pytest.raises(ValueError, match="needs initial_state"):
        judge_record(rec, backend, cfg)

    other = tmp_path / "other"
    other.mkdir()
    (other / RUN_FILE).write_text((run_dir / RUN_FILE).read_text())
    TraceWriter(other / TRACES_FILE).write(trace())  # task_set "y": not tasks/v1
    with pytest.raises(ValueError, match="another task set"):
        run_judge(config(tmp_path / "x", [other], view="state"), backend)
