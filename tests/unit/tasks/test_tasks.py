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


@pytest.mark.parametrize("directory", ["v1", "v1-seed1", "v1-seed2", "v2", "v3", "v4"])
def test_committed_task_sets_are_reproduced_by_their_generator(
    directory: str, tmp_path: Path
) -> None:
    committed = Manifest.model_validate_json((TASKS_ROOT / directory / "manifest.json").read_text())
    tasks = generate(
        committed.per_family, committed.seed, committed.generator_version, committed.families
    )
    again = write_tasks(
        tmp_path,
        tasks,
        seed=committed.seed,
        per_family=committed.per_family,
        generator_version=committed.generator_version,
        families=committed.families,
    )
    assert again == committed
    assert (tmp_path / "manifest.json").read_bytes() == (
        TASKS_ROOT / directory / "manifest.json"
    ).read_bytes()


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
        build_task("cancel_event", 0, 0, version=6)


def test_version_4_adds_tool_failure_variants_to_version_1() -> None:
    v1 = generate(per_family=5, seed=0, version=1)
    v4 = generate(per_family=5, seed=0, version=4)
    for old, new in zip(v1, v4, strict=True):
        assert new.variants[: len(old.variants)] == old.variants
        extra = new.variants[len(old.variants) :]
        if old.family == "noop_or_refuse":
            assert extra == []
            continue
        transient, ambiguous = extra
        assert (transient.name, ambiguous.name) == ("transient_error", "ambiguous_error")
        assert transient.fault and ambiguous.fault
        assert (transient.fault.effect, ambiguous.fault.effect) == ("none", "applied")
        assert transient.expected == ambiguous.expected == old.original.expected
        assert len(transient.reference) == len(old.original.reference) + 1
        assert ambiguous.reference == old.original.reference
        assert check_task(new) == []
    # Variants without a fault serialise exactly as before faults existed.
    assert "fault" not in v1[0].model_dump_json()
    assert '"fault":{"tool":' in v4[0].model_dump_json()


def test_check_flags_a_fault_that_never_fires() -> None:
    task = next(t for t in generate(per_family=1, seed=0, version=4) if t.family == "cancel_event")
    broken = task.variant("transient_error").model_copy(update={"reference": []})
    variants = [broken if v.name == "transient_error" else v for v in task.variants]
    problems = check_task(task.model_copy(update={"variants": variants}))
    assert any("did not fire" in p for p in problems)


def test_generating_some_families_gives_the_same_tasks() -> None:
    some = generate(per_family=3, seed=2, version=1, families=["reschedule_event"])
    every = generate(per_family=3, seed=2, version=1)
    assert some == [t for t in every if t.family == "reschedule_event"]
    with pytest.raises(ValueError, match="unknown families: nope"):
        generate(per_family=1, seed=0, families=["nope"])
