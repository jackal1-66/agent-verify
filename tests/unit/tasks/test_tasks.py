from pathlib import Path

import pytest

from agent_verify.tasks.check import check_task
from agent_verify.tasks.families import FAMILIES
from agent_verify.tasks.generate import STATED_POLICIES, build_task, generate
from agent_verify.tasks.schema import Task
from agent_verify.tasks.store import Manifest, load_tasks, write_tasks

TASKS = generate(per_family=25, seed=0)


def test_generation_is_deterministic() -> None:
    again = generate(per_family=25, seed=0)
    assert [t.model_dump_json() for t in again] == [t.model_dump_json() for t in TASKS]
    assert build_task("cancel_event", 3, 1) != build_task("cancel_event", 3, 0)


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t.id)
def test_every_task_is_solvable_and_consistent(task: Task) -> None:
    assert check_task(task) == []


def test_split_sizes() -> None:
    dev = [t for t in TASKS if t.split == "dev"]
    assert len(dev) == 5 * len(FAMILIES)
    assert len(TASKS) == 25 * len(FAMILIES)


def test_store_round_trip_and_tamper_detection(tmp_path: Path) -> None:
    subset = [t for t in TASKS if t.family in ("cancel_event", "noop_or_refuse")][:30]
    write_tasks(tmp_path, subset, seed=0, per_family=25)
    assert sorted(t.id for t in load_tasks(tmp_path)) == sorted(t.id for t in subset)
    assert (tmp_path / "schema.json").exists()
    path = tmp_path / "cancel_event.jsonl"
    path.write_text(path.read_text().replace("Cancel", "Keep", 1))
    with pytest.raises(ValueError, match="hash"):
        load_tasks(tmp_path)


def test_task_validation_rejects_malformed_tasks() -> None:
    data = TASKS[0].model_dump(mode="json")
    data["variants"] = data["variants"][1:]
    with pytest.raises(ValueError, match="original"):
        Task.model_validate(data)
    data = TASKS[0].model_dump(mode="json")
    data["variants"][0]["outcome"][0]["where"]["body"]["op"] = "fuzzy"
    with pytest.raises(ValueError):
        Task.model_validate(data)


TASKS_ROOT = Path(__file__).resolve().parents[3] / "tasks"


@pytest.mark.parametrize("directory", ["v1", "v1-seed1", "v2", "v3"])
def test_committed_task_sets_are_reproduced_by_their_generator(
    directory: str, tmp_path: Path
) -> None:
    committed = Manifest.model_validate_json((TASKS_ROOT / directory / "manifest.json").read_text())
    tasks = generate(committed.per_family, committed.seed, committed.generator_version)
    again = write_tasks(
        tmp_path,
        tasks,
        seed=committed.seed,
        per_family=committed.per_family,
        generator_version=committed.generator_version,
    )
    assert again == committed


@pytest.mark.parametrize("version", [2, 3])
def test_later_versions_only_state_the_two_contrast_policies(version: int) -> None:
    v1 = generate(per_family=5, seed=0, version=1)
    for old, new in zip(v1, generate(per_family=5, seed=0, version=version), strict=True):
        policy = STATED_POLICIES[version].get(old.family)
        assert (policy is not None) == (old.family in ("message_contact", "create_reminder"))
        for a, b in zip(old.variants, new.variants, strict=True):
            expected = f"{a.instruction} {policy}" if policy else a.instruction
            assert b.instruction == expected
            assert b.model_copy(update={"instruction": a.instruction}) == a
    with pytest.raises(ValueError, match="generator version"):
        build_task("cancel_event", 0, 0, version=4)
