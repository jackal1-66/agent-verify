from datetime import datetime

from agent_verify.env.diff import SINGLETON_KEY, diff
from agent_verify.env.records import Reminder, World


def test_identical_states_have_no_diff(world: World) -> None:
    assert diff(world, world.snapshot()) == []


def test_reordering_a_collection_is_not_a_change(world: World) -> None:
    after = world.snapshot()
    after.contacts = dict(reversed(list(after.contacts.items())))
    assert diff(world, after) == []


def test_clock_and_id_counter_are_not_state_changes(world: World) -> None:
    after = world.snapshot()
    after.now = datetime(2030, 1, 1)
    after.new_id("x")
    assert diff(world, after) == []


def test_added_removed_and_modified_records_are_sorted(world: World) -> None:
    after = world.snapshot()
    after.reminders["r0"] = Reminder(id="r0", title="New")
    del after.events["e2"]
    after.contacts["c1"].phone = None
    changes = diff(world, after)
    assert [(c.collection, c.key, c.kind) for c in changes] == [
        ("contacts", "c1", "modified"),
        ("events", "e2", "removed"),
        ("reminders", "r0", "added"),
    ]
    assert changes[0].changed_fields() == {"phone": ("+1 555 0101", None)}
    assert changes[1].after is None and changes[1].before is not None
    assert changes[2].changed_fields() == {}


def test_settings_diff_as_single_record(world: World) -> None:
    after = world.snapshot()
    after.settings.airplane_mode = True
    (change,) = diff(world, after)
    assert (change.collection, change.key, change.kind) == ("settings", SINGLETON_KEY, "modified")
    assert change.changed_fields() == {"airplane_mode": (False, True)}
