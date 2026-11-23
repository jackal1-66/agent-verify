"""Taxonomy labels and aggregate measurements on hand-built trajectories."""

import json
from typing import Any

import pytest

from agent_verify.agent.backend import ChatMessage, SamplingParams, ToolCallRequest, Usage
from agent_verify.analysis.measure import measure
from agent_verify.analysis.score import ScoredEpisode, score
from agent_verify.analysis.taxonomy import label
from agent_verify.env.diff import diff
from agent_verify.env.toolbox import default_registry
from agent_verify.run.traces import TraceRecord
from agent_verify.tasks.generate import build_task
from agent_verify.tasks.schema import Task, ToolCall, Variant
from agent_verify.tasks.verifiers import replay
from agent_verify.tasks.worldgen import call

REGISTRY = default_registry()


def record(
    task: Task,
    variant: Variant,
    calls: list[ToolCall],
    *,
    sample: int = 0,
    termination: Any = "final_answer",
) -> TraceRecord:
    final, _ = replay(variant, calls)
    messages = [ChatMessage(role="user", content=variant.instruction)]
    for i, c in enumerate(calls):
        request = ToolCallRequest(id=f"c{i}", name=c.name, arguments=json.dumps(c.arguments))
        messages.append(ChatMessage(role="assistant", tool_calls=[request]))
    messages.append(ChatMessage(role="assistant", content="done"))
    return TraceRecord(
        run="t",
        task_id=task.id,
        family=task.family,
        split=task.split,
        variant=variant.name,
        variant_kind=variant.kind,
        sample=sample,
        seed=0,
        model="m",
        revision="r",
        backend="fake",
        sampling=SamplingParams(),
        code_version="x",
        task_set="y",
        messages=messages,
        termination=termination,
        steps=len(calls) + 1,
        retries=0,
        backend_errors=[],
        usage=Usage(),
        changes=diff(variant.initial_state, final),
        started_at="2026-01-01T00:00:00+00:00",
        duration_s=0.0,
    )


def scored(task: Task, variant: Variant, calls: list[ToolCall], **kw: Any) -> ScoredEpisode:
    return score(record(task, variant, calls, **kw), variant, REGISTRY)


TASK = build_task("message_contact", 1, 0)
ORIGINAL = TASK.original
TARGET = ORIGINAL.reference[-1].arguments["contact_id"]
BODY = ORIGINAL.reference[-1].arguments["body"]
OTHER = next(c for c in ORIGINAL.initial_state.contacts if c != TARGET)
REMINDER = next(iter(ORIGINAL.initial_state.reminders))


@pytest.mark.parametrize(
    ("calls", "termination", "expected"),
    [
        (ORIGINAL.reference, "final_answer", "success"),
        ([], "format_error", "format_error"),
        ([], "timeout", "infra_error"),
        ([call("get_settings")], "step_limit", "loop_or_step_limit"),
        ([call("create_reminder", title=BODY)], "final_answer", "wrong_tool"),
        (
            [*ORIGINAL.reference, call("delete_reminder", reminder_id=REMINDER)],
            "final_answer",
            "collateral_change",
        ),
        (
            [call("send_message", contact_id="c999", body=BODY)],
            "final_answer",
            "hallucinated_entity",
        ),
        ([call("teleport")], "final_answer", "hallucinated_entity"),
        ([call("send_message", contact_id=OTHER, body=BODY)], "final_answer", "wrong_arguments"),
        ([call("search_contacts", query="x")], "final_answer", "premature_stop"),
    ],
)
def test_labels(calls: list[ToolCall], termination: str, expected: str) -> None:
    assert label(scored(TASK, ORIGINAL, calls, termination=termination), ORIGINAL, REGISTRY) == (
        expected
    )


def episodes_for(task: Task, sample: int, plans: dict[str, list[ToolCall]]) -> list[ScoredEpisode]:
    """One episode per variant; variants not in `plans` follow their reference."""
    return [scored(task, v, plans.get(v.name, v.reference), sample=sample) for v in task.variants]


def test_measure_classifies_false_positives_and_robustness() -> None:
    task = TASK
    collateral = [*task.original.reference, call("delete_reminder", reminder_id=REMINDER)]
    lucky_contrast = task.original.reference  # sends a message on the ambiguous contrast
    episodes = (
        episodes_for(task, 0, {})  # robust pass
        + episodes_for(task, 1, {"original": collateral})  # collateral false positive
        + episodes_for(task, 2, {"contrast": lucky_contrast})  # coincidental false positive
        + episodes_for(task, 3, {"original": [], "repeat": []})  # outright failure
    )
    m = measure("m", [task], episodes)
    assert m.samples_per_task == 4
    assert m.success["outcome"].value == pytest.approx(3 / 4)
    assert m.success["strict"].value == pytest.approx(2 / 4)
    assert m.success["robust"].value == pytest.approx(1 / 4)
    assert m.outcome_passes == 3
    assert m.false_positive_counts == {"collateral": 1, "coincidental": 1, "other": 0}
    assert m.false_positive_share.value == pytest.approx(2 / 3)
    assert m.variant_failure_given_strict["contrast"].value == pytest.approx(1 / 2)
    assert m.variant_failure_given_strict["repeat"].value == 0.0
    assert m.labels["success"] == 2 and m.labels["collateral_change"] == 1
    assert m.paired_differences["outcome - strict"].value == pytest.approx(1 / 4)
    assert m.pass_at_k["robust"][4].value == 1.0


def test_measure_rejects_incomplete_samples() -> None:
    episodes = [e for e in episodes_for(TASK, 0, {}) if e.record.variant != "rename"]
    with pytest.raises(ValueError, match="rename"):
        measure("m", [TASK], episodes)


def test_replay_mismatch_is_detected() -> None:
    tampered = record(TASK, ORIGINAL, ORIGINAL.reference).model_copy(update={"changes": []})
    with pytest.raises(ValueError, match="does not reproduce"):
        score(tampered, ORIGINAL, REGISTRY)
