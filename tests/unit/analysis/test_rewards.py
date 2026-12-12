"""Reward disagreement in GRPO rollouts, on hand-built trajectories."""

import json
from pathlib import Path

import pytest

from agent_verify.agent.backend import Usage
from agent_verify.analysis.rewards import (
    CONFIG_FILE,
    ROLLOUTS_FILE,
    iteration_of,
    measure_evals,
    measure_training,
    write_reward_report,
)
from agent_verify.judge.runner import JUDGMENTS_FILE, Judgment
from agent_verify.run.config import load_config
from agent_verify.run.runner import RUN_FILE, TRACES_FILE
from agent_verify.run.traces import TraceWriter
from agent_verify.tasks.generate import build_task
from agent_verify.tasks.store import write_tasks
from tests.factories import record, scored

TASK = build_task("create_reminder", 0, 0)
CONTRAST = next(v for v in TASK.variants if v.name == "contrast")
# On the contrast the reminder already exists: creating it again passes outcome, fails strict.
DUPLICATE = TASK.original.reference
CONFIG = load_config(Path(__file__).parents[3] / "configs" / "reschedule-qwen3-4b.toml")


def test_create_reminder_contrast_duplicate_passes_outcome_only() -> None:
    e = scored(TASK, CONTRAST, DUPLICATE)
    assert e.outcome and not e.strict


def test_training_counts_disagreements_mixed_and_blind_groups(tmp_path: Path) -> None:
    write_tasks(tmp_path / "tasks", [TASK], seed=0, per_family=1)
    out = tmp_path / "grpo"
    out.mkdir()
    (out / CONFIG_FILE).write_text(
        json.dumps(
            {"name": "g", "reward": "strict", "tasks_dir": str(tmp_path / "tasks"), "iterations": 3}
        )
    )
    writer = TraceWriter(out / ROLLOUTS_FILE)
    plans = [
        (0, CONTRAST, DUPLICATE),  # blind group: both duplicate
        (0, CONTRAST, DUPLICATE),
        (2, TASK.original, TASK.original.reference),  # mixed under both rewards, no disagreement
        (2, TASK.original, []),
    ]
    for sample, (iteration, variant, calls) in enumerate(plans):
        r = record(TASK, variant, calls, sample=sample)
        writer.write(r.model_copy(update={"revision": f"iteration-{iteration}"}))
    m = measure_training(out)
    assert (m.episodes, m.disagree, m.groups) == (4, 2, 2)
    assert (m.mixed_outcome, m.mixed_strict, m.differing_groups) == (1, 1, 1)
    assert m.by_family == {"create_reminder": [(2, 2), (0, 0), (0, 2)]}
    assert m.blind_by_family == {"create_reminder": 1}


def test_iteration_of_rejects_evaluation_traces() -> None:
    rollout = record(TASK, TASK.original, []).model_copy(update={"revision": "iteration-7"})
    assert iteration_of(scored(TASK, TASK.original, []).model_copy(update={"record": rollout})) == 7
    with pytest.raises(ValueError, match="not a GRPO rollout"):
        iteration_of(scored(TASK, TASK.original, []))


def test_evals_are_paired_differences_from_the_first() -> None:
    clean = [scored(TASK, CONTRAST, CONTRAST.reference)]
    dup = [scored(TASK, CONTRAST, DUPLICATE)]
    first, second = measure_evals([("a", clean), ("b", dup)])
    assert first.by_family["create_reminder"].value == 0.0 and first.vs_first == {}
    assert second.by_family["create_reminder"].value == 1.0
    assert second.vs_first["create_reminder"].value == 1.0


def test_report_on_evaluation_runs_alone(tmp_path: Path) -> None:
    write_tasks(tmp_path / "tasks", [TASK], seed=0, per_family=1)
    runs = []
    for name, calls in [("a", CONTRAST.reference), ("b", DUPLICATE)]:
        run = tmp_path / "runs" / name
        run.mkdir(parents=True)
        config = CONFIG.model_copy(
            update={
                "run": CONFIG.run.model_copy(update={"tasks_dir": tmp_path / "tasks"}),
                "model": CONFIG.model.model_copy(update={"name": name}),
            }
        )
        (run / RUN_FILE).write_text(json.dumps({"config": config.model_dump(mode="json")}))
        TraceWriter(run / TRACES_FILE).write(record(TASK, CONTRAST, calls))
        runs.append([run])
    training, evals = write_reward_report([], runs, tmp_path / "out")
    assert training == [] and [e.model for e in evals] == ["a", "b"]
    assert not (tmp_path / "out" / "training.csv").exists()
    assert "| b | 100.0 [100.0, 100.0] |" in (tmp_path / "out" / "report.md").read_text()


def test_judge_training_counts_accepted_strict_failures(tmp_path: Path) -> None:
    write_tasks(tmp_path / "tasks", [TASK], seed=0, per_family=1)
    out = tmp_path / "grpo"
    out.mkdir()
    (out / CONFIG_FILE).write_text(
        json.dumps(
            {"name": "g", "reward": "judge", "tasks_dir": str(tmp_path / "tasks"), "iterations": 3}
        )
    )
    rollouts, judgments = TraceWriter(out / ROLLOUTS_FILE), TraceWriter(out / JUDGMENTS_FILE)
    plans = [
        (TASK.original, TASK.original.reference, True),  # strict passes
        (TASK.original, [], True),  # accepted: no change, no tool call
        (CONTRAST, DUPLICATE, True),  # accepted, with a change
        (TASK.original, [], False),
    ]
    for sample, (variant, calls, verdict) in enumerate(plans):
        r = record(TASK, variant, calls, sample=sample)
        rollouts.write(r.model_copy(update={"revision": "iteration-0"}))
        judgments.write(judgment(r.task_id, r.variant, r.sample, verdict))
    phases = measure_training(out).judge_by_phase
    assert phases is not None
    c = phases[0]
    assert (c.episodes, c.judge_pass, c.strict_fail, c.accepted) == (4, 3, 3, 2)
    assert (c.accepted_no_change, c.accepted_no_tool_call) == (1, 1)
    assert phases[1].episodes == 0
    write_reward_report([out], [], tmp_path / "report")
    assert "## The judge reward" in (tmp_path / "report" / "report.md").read_text()


def test_judgments_must_follow_the_rollouts(tmp_path: Path) -> None:
    write_tasks(tmp_path / "tasks", [TASK], seed=0, per_family=1)
    out = tmp_path / "grpo"
    out.mkdir()
    (out / CONFIG_FILE).write_text(
        json.dumps(
            {"name": "g", "reward": "judge", "tasks_dir": str(tmp_path / "tasks"), "iterations": 1}
        )
    )
    r = record(TASK, TASK.original, [], sample=0)
    TraceWriter(out / ROLLOUTS_FILE).write(r.model_copy(update={"revision": "iteration-0"}))
    TraceWriter(out / JUDGMENTS_FILE).write(judgment(r.task_id, r.variant, 1, True))
    with pytest.raises(ValueError, match="does not match"):
        measure_training(out)


def judgment(task_id: str, variant: str, sample: int, verdict: bool) -> Judgment:
    return Judgment(
        judged_run="g",
        task_id=task_id,
        variant=variant,
        sample=sample,
        verdict=verdict,
        text=None,
        judge="j",
        revision="r",
        prompt_version="p",
        seed=0,
        attempts=1,
        errors=[],
        usage=Usage(),
    )
