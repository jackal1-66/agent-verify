import pydantic
import pytest

from agent_verify.env.records import World


def test_json_round_trip_preserves_state_and_order(world: World) -> None:
    restored = World.model_validate_json(world.model_dump_json())
    assert restored == world
    assert list(restored.contacts) == list(world.contacts)


def test_snapshot_is_independent(world: World) -> None:
    snap = world.snapshot()
    world.contacts["c1"].name = "Changed"
    world.settings.airplane_mode = True
    assert snap.contacts["c1"].name == "Ana Ruiz"
    assert snap.settings.airplane_mode is False


def test_new_ids_are_deterministic(world: World) -> None:
    other = world.snapshot()
    assert [world.new_id("e"), world.new_id("m")] == [other.new_id("e"), other.new_id("m")]
    assert world.new_id("e") == "e_new3"


def test_unknown_fields_are_rejected_on_load(world: World) -> None:
    data = world.model_dump(mode="json")
    data["contacts"]["c1"]["nickname"] = "A"
    with pytest.raises(pydantic.ValidationError):
        World.model_validate(data)
