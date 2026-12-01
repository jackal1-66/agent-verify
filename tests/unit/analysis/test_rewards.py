"""Reward disagreement in GRPO rollouts, on hand-built trajectories."""

import json
from pathlib import Path

import pytest

from agent_verify.analysis.rewards import (
    CONFIG_FILE,
    ROLLOUTS_FILE,
    iteration_of,
    measure_evals,
    measure_training,
)
from agent_verify.run.traces import TraceWriter
from agent_verify.tasks.generate import build_task
from agent_verify.tasks.store import write_tasks
from tests.factories import record, scored

TASK = build_task("create_reminder", 0, 0)
CONTRAST = next(v for v in TASK.variants if v.name == "contrast")
# On the contrast the reminder already exists: creating it again passes outcome, fails strict.
DUPLICATE = TASK.original.reference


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
