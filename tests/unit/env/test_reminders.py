from datetime import datetime
from typing import Any

from agent_verify.env.records import World


def test_create_reminder_with_and_without_due(world: World, call: Any) -> None:
    assert call("create_reminder", title="Call mum").ok
    call("create_reminder", title="Renew passport", due="2027-01-15T09:00")
    assert world.reminders["r_new1"].due is None
    assert world.reminders["r_new2"].due == datetime(2027, 1, 15, 9, 0)


def test_list_reminders_hides_completed_by_default(call: Any) -> None:
    assert [r["id"] for r in call("list_reminders").output] == ["r1"]
    assert [r["id"] for r in call("list_reminders", include_completed=True).output] == ["r1", "r2"]


def test_complete_reminder(world: World, call: Any) -> None:
    assert call("complete_reminder", reminder_id="r1").ok
    assert world.reminders["r1"].completed


def test_complete_reminder_errors(call: Any) -> None:
    assert call("complete_reminder", reminder_id="r2").error.code == "precondition_failed"
    assert call("complete_reminder", reminder_id="zz").error.code == "not_found"


def test_delete_reminder(world: World, call: Any) -> None:
    assert call("delete_reminder", reminder_id="r2").ok
    assert set(world.reminders) == {"r1"}
    assert call("delete_reminder", reminder_id="r2").error.code == "not_found"
