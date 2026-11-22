from datetime import datetime
from typing import Any

from agent_verify.env.records import World


def test_list_events_spans_year_boundary_and_sorts_by_start(call: Any) -> None:
    result = call("list_events", start_date="2026-12-31", end_date="2027-01-02")
    assert [e["id"] for e in result.output] == ["e1", "e2"]


def test_list_events_includes_events_overlapping_the_window(world: World, call: Any) -> None:
    call("create_event", title="Overnight", start="2026-12-30T23:00", end="2027-01-01T01:00")
    listed = call("list_events", start_date="2026-12-31", end_date="2026-12-31")
    ids = [e["id"] for e in listed.output]
    assert ids == ["e_new1", "e1"]


def test_list_events_rejects_reversed_window(call: Any) -> None:
    result = call("list_events", start_date="2027-01-02", end_date="2026-12-31")
    assert result.error.code == "invalid_arguments"


def test_create_event(world: World, call: Any) -> None:
    result = call("create_event", title="Lunch", start="2027-01-01T12:00", end="2027-01-01T13:00")
    assert result.ok
    assert world.events["e_new1"].start == datetime(2027, 1, 1, 12, 0)


def test_create_event_allows_overlap(call: Any) -> None:
    result = call("create_event", title="Clash", start="2026-12-31T14:30", end="2026-12-31T15:30")
    assert result.ok


def test_create_event_requires_end_after_start(world: World, call: Any) -> None:
    result = call("create_event", title="Bad", start="2027-01-01T13:00", end="2027-01-01T13:00")
    assert result.error.code == "precondition_failed"
    assert "e_new1" not in world.events


def test_create_event_rejects_unparseable_and_timezone_aware_times(call: Any) -> None:
    bad = call("create_event", title="X", start="tomorrow 3pm", end="2027-01-01T13:00")
    assert bad.error.code == "invalid_arguments"
    aware = call("create_event", title="X", start="2027-01-01T12:00Z", end="2027-01-01T13:00")
    assert aware.error.code == "invalid_arguments"


def test_update_event_reschedules_across_year(world: World, call: Any) -> None:
    result = call("update_event", event_id="e1", start="2027-01-04T14:00", end="2027-01-04T15:00")
    assert result.ok
    assert world.events["e1"].start == datetime(2027, 1, 4, 14, 0)
    assert world.events["e1"].title == "Dentist"


def test_update_event_checks_resulting_interval(world: World, call: Any) -> None:
    result = call("update_event", event_id="e1", start="2026-12-31T16:00")
    assert result.error.code == "precondition_failed"
    assert world.events["e1"].start == datetime(2026, 12, 31, 14, 0)


def test_update_event_errors(call: Any) -> None:
    assert call("update_event", event_id="e1").error.code == "invalid_arguments"
    assert call("update_event", event_id="nope", title="X").error.code == "not_found"


def test_delete_event(world: World, call: Any) -> None:
    assert call("delete_event", event_id="e2").ok
    assert set(world.events) == {"e1"}
    assert call("delete_event", event_id="e2").error.code == "not_found"
