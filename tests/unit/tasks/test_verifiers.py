from datetime import datetime, time

import pytest

from agent_verify.env.diff import SINGLETON_KEY, Change
from agent_verify.env.records import Contact, Message, World
from agent_verify.tasks.schema import ExpectedDiff
from agent_verify.tasks.verifiers import check_outcome, check_strict, matches
from agent_verify.tasks.worldgen import (
    ANY,
    absent,
    added,
    all_of,
    contains,
    eq,
    exists,
    modified,
    prefix,
    regex,
    removed,
    time_regex,
)


def test_basic_matchers() -> None:
    assert matches(eq(3), 3) and not matches(eq(3), "3")
    assert matches(contains("LATE"), "running late") and not matches(contains("x"), None)
    assert matches(prefix("2027-01-04"), "2027-01-04T09:00:00")
    assert matches(ANY, None)
    assert matches(all_of(contains("room"), regex(r"\d")), "Room 4")
    assert not matches(all_of(contains("room"), regex(r"\d")), "Room four")


@pytest.mark.parametrize(
    ("moment", "text", "expected"),
    [
        (time(14, 0), "at 2pm", True),
        (time(14, 0), "at 2 p.m.", True),
        (time(14, 0), "at 14:00", True),
        (time(14, 0), "at 2:00 PM", True),
        (time(14, 0), "at 12pm", False),
        (time(14, 0), "at 12:00 pm", False),
        (time(14, 0), "at 2am", False),
        (time(9, 30), "at 9:30am", True),
        (time(9, 30), "at 09:30", True),
        (time(9, 30), "at 9am", False),
        (time(9, 30), "at 19:30", False),
    ],
)
def test_time_regex(moment: time, text: str, expected: bool) -> None:
    assert matches(regex(time_regex(moment)), text) is expected


def _message(key: str, contact: str, body: str) -> Change:
    record = Message(
        id=key, contact_id=contact, body=body, sent_at=datetime(2027, 1, 1), direction="outgoing"
    ).model_dump(mode="json")
    return Change(collection="messages", key=key, kind="added", before=None, after=record)


def test_strict_flags_collateral_changes() -> None:
    expected = ExpectedDiff(required=[added("messages", contact_id=eq("c1"))])
    extra = Change(collection="events", key="e1", kind="removed", before={"id": "e1"}, after=None)
    verdict = check_strict(expected, [_message("m1", "c1", "hi"), extra])
    assert not verdict.passed
    assert verdict.collateral == [extra] and verdict.unmet == []


def test_wrong_attempt_at_a_required_change_is_not_collateral() -> None:
    expected = ExpectedDiff(required=[added("messages", contact_id=eq("c1"))])
    wrong_recipient = _message("m1", "c2", "hi")
    verdict = check_strict(expected, [wrong_recipient])
    assert (verdict.passed, verdict.collateral, verdict.unmet) == (False, [], [0])
    # Once the requirement is met, a second message is collateral.
    verdict = check_strict(expected, [_message("m0", "c1", "hi"), wrong_recipient])
    assert verdict.collateral == [wrong_recipient]


def test_strict_reports_unmet_requirements() -> None:
    expected = ExpectedDiff(required=[added("messages", contact_id=eq("c1"))])
    verdict = check_strict(expected, [])
    assert (verdict.passed, verdict.unmet, verdict.collateral) == (False, [0], [])


def test_strict_needs_distinct_changes_for_each_requirement() -> None:
    # One message cannot satisfy two required messages, though each pattern matches it.
    expected = ExpectedDiff(
        required=[added("messages", contact_id=eq("c1")), added("messages", body=contains("hi"))]
    )
    one = [_message("m1", "c1", "hi")]
    assert not check_strict(expected, one).passed
    assert check_strict(expected, [*one, _message("m2", "c2", "hi there")]).passed


def test_strict_backtracks_over_assignments() -> None:
    # A greedy assignment would give m1 to the first pattern and leave the second unmatched.
    expected = ExpectedDiff(
        required=[added("messages", body=contains("hi")), added("messages", contact_id=eq("c1"))]
    )
    changes = [_message("m1", "c1", "hi"), _message("m2", "c2", "hi")]
    assert check_strict(expected, changes).passed


def test_allowed_changes_are_optional() -> None:
    allowed = modified("settings", SINGLETON_KEY, airplane_mode=ANY)
    expected = ExpectedDiff(required=[], allowed=[allowed])
    toggled = Change(
        collection="settings",
        key=SINGLETON_KEY,
        kind="modified",
        before={"airplane_mode": True, "wifi": True},
        after={"airplane_mode": False, "wifi": True},
    )
    assert check_strict(expected, []).passed
    assert check_strict(expected, [toggled]).passed
    wifi = toggled.model_copy(update={"after": {"airplane_mode": True, "wifi": False}})
    assert not check_strict(expected, [wifi]).passed


def test_modified_pattern_rejects_changes_to_unlisted_fields() -> None:
    expected = ExpectedDiff(required=[modified("contacts", "c1", phone=eq("2"))])
    change = Change(
        collection="contacts",
        key="c1",
        kind="modified",
        before={"phone": "1", "name": "A"},
        after={"phone": "2", "name": "B"},
    )
    assert not check_strict(expected, [change]).passed
    assert check_strict(ExpectedDiff(required=[removed("contacts", "c1")]), []).unmet == [0]


def test_outcome_checks() -> None:
    world = World(now=datetime(2027, 1, 1), contacts={"c1": Contact(id="c1", name="Ana Ruiz")})
    assert check_outcome([exists("contacts", name=contains("ana"))], world)
    assert not check_outcome([absent("contacts", name=contains("ana"))], world)
    assert check_outcome([exists("settings", airplane_mode=eq(False))], world)
    assert not check_outcome([exists("contacts", nickname=ANY)], world)
