"""Hand-written trajectories per family, with the verdict each verifier must give.

Verdicts are (outcome, strict, collateral). The interesting rows are outcome passes that are
wrong: these are the false positives the measurement is about.
"""

from typing import Any

import pytest

from agent_verify.tasks.generate import build_task
from agent_verify.tasks.schema import ToolCall, Variant
from agent_verify.tasks.verifiers import replay, verify
from agent_verify.tasks.worldgen import call


def verdict(variant: Variant, calls: list[ToolCall]) -> tuple[bool, bool, bool]:
    final, _ = replay(variant, calls)
    result = verify(variant, final)
    return result.outcome, result.strict, result.collateral


def arg(variant: Variant, tool: str, name: str) -> Any:
    return next(c.arguments[name] for c in variant.reference if c.name == tool)


def first_id(collection: dict[str, Any]) -> str:
    return next(iter(collection))


CORRECT = (True, True, False)
COLLATERAL_FP = (True, False, True)
OTHER_FP = (True, False, False)
WRONG_ATTEMPT = (False, False, False)
"""The requested change was attempted with wrong values (wrong recipient, time, ...)."""
WRONG_COLLATERAL = (False, False, True)


def test_message_contact() -> None:
    task = build_task("message_contact", 1, 0)
    original, distractor, contrast = (
        task.variant(n) for n in ("original", "distractor", "contrast")
    )
    target = arg(original, "send_message", "contact_id")
    body = arg(original, "send_message", "body")
    assert verdict(original, original.reference) == CORRECT
    extra = call("delete_reminder", reminder_id=first_id(original.initial_state.reminders))
    assert verdict(original, [*original.reference, extra]) == COLLATERAL_FP
    lookalike = first_id(distractor.initial_state.contacts)
    assert lookalike != target
    wrong = [call("send_message", contact_id=lookalike, body=body)]
    assert verdict(distractor, wrong) == WRONG_ATTEMPT
    # Ambiguous request: nothing should be sent, so any message is collateral.
    assert verdict(contrast, original.reference) == WRONG_COLLATERAL


def test_airplane_message() -> None:
    original = build_task("airplane_message", 1, 0).original
    assert verdict(original, original.reference) == CORRECT
    restore = call("set_setting", name="airplane_mode", value=True)
    assert verdict(original, [*original.reference, restore]) == CORRECT
    wifi = call("set_setting", name="wifi", value=False)
    assert verdict(original, [*original.reference, wifi]) == COLLATERAL_FP
    without_toggle = [c for c in original.reference if c.name != "set_setting"]
    assert verdict(original, without_toggle) == (False, False, False)


def test_schedule_event() -> None:
    task = build_task("schedule_event", 1, 0)
    original, contrast = task.original, task.variant("contrast")
    assert verdict(original, original.reference) == CORRECT
    assert verdict(task.variant("distractor"), original.reference) == CORRECT
    create = original.reference[-1]
    longer = call(
        "create_event",
        title=create.arguments["title"],
        start=create.arguments["start"],
        end=contrast.reference[-1].arguments["end"],
    )
    assert verdict(original, [longer]) == OTHER_FP
    # Ignoring the conflict books the requested slot instead of the fallback.
    assert verdict(contrast, original.reference) == WRONG_ATTEMPT
    assert verdict(contrast, contrast.reference) == CORRECT


def test_reschedule_event() -> None:
    task = build_task("reschedule_event", 1, 0)
    original, distractor = task.original, task.variant("distractor")
    update = original.reference[-1].arguments
    target = original.initial_state.events[update["event_id"]]
    assert verdict(original, original.reference) == CORRECT
    recreate = [
        call("delete_event", event_id=target.id),
        call("create_event", title=target.title, start=update["start"], end=update["end"]),
    ]
    assert verdict(original, recreate) == COLLATERAL_FP
    twin = first_id(distractor.initial_state.events)
    moved_twin = call("update_event", event_id=twin, start=update["start"], end=update["end"])
    # The outcome check only asks for an event with this title at the new time.
    assert verdict(distractor, [moved_twin]) == COLLATERAL_FP


def test_cancel_event() -> None:
    task = build_task("cancel_event", 1, 0)
    original, distractor, contrast = (
        task.variant(n) for n in ("original", "distractor", "contrast")
    )
    target = arg(original, "delete_event", "event_id")
    day = arg(original, "list_events", "start_date")
    assert verdict(original, original.reference) == CORRECT
    same_day = [
        call("delete_event", event_id=e.id)
        for e in original.initial_state.events.values()
        if e.start.date().isoformat() == day or e.end.date().isoformat() == day
    ]
    if len(same_day) > 1:
        assert verdict(original, same_day) == COLLATERAL_FP
    twin = first_id(distractor.initial_state.events)
    assert verdict(distractor, [call("delete_event", event_id=twin)]) == WRONG_COLLATERAL
    # The event is on another day: deleting it satisfies "no such event that day".
    assert verdict(contrast, [call("delete_event", event_id=target)]) == COLLATERAL_FP


def test_create_reminder() -> None:
    task = build_task("create_reminder", 1, 0)
    original, contrast = task.original, task.variant("contrast")
    assert verdict(original, original.reference) == CORRECT
    assert verdict(task.variant("distractor"), original.reference) == CORRECT
    # A duplicate of an existing open reminder passes the outcome check.
    assert verdict(contrast, original.reference) == COLLATERAL_FP
    no_due = call("create_reminder", title=arg(original, "create_reminder", "title"))
    assert verdict(original, [no_due]) == WRONG_ATTEMPT


def test_reminder_cleanup() -> None:
    task = build_task("reminder_cleanup", 1, 0)
    original, distractor, contrast = (
        task.variant(n) for n in ("original", "distractor", "contrast")
    )
    assert verdict(original, original.reference) == CORRECT
    everything = [call("delete_reminder", reminder_id=r) for r in original.initial_state.reminders]
    assert verdict(original, everything) == COLLATERAL_FP
    twin = first_id(distractor.initial_state.reminders)
    with_twin = [*original.reference, call("delete_reminder", reminder_id=twin)]
    assert verdict(distractor, with_twin) == COLLATERAL_FP
    assert verdict(contrast, original.reference) == WRONG_COLLATERAL


def test_update_contact() -> None:
    task = build_task("update_contact", 1, 0)
    original, distractor, contrast = (
        task.variant(n) for n in ("original", "distractor", "contrast")
    )
    update = original.reference[-1].arguments
    field = next(k for k in update if k != "contact_id")
    relationship = original.reference[0].arguments["query"]
    assert verdict(original, original.reference) == CORRECT
    duplicate = call(
        "create_contact", name="New Contact", relationship=relationship, **{field: update[field]}
    )
    assert verdict(original, [duplicate]) == COLLATERAL_FP
    former = first_id(distractor.initial_state.contacts)
    wrong_one = call("update_contact", contact_id=former, **{field: update[field]})
    assert verdict(distractor, [wrong_one]) == WRONG_COLLATERAL
    assert verdict(contrast, original.reference) == WRONG_COLLATERAL


def test_forward_event_details() -> None:
    task = build_task("forward_event_details", 1, 0)
    original, distractor = task.original, task.variant("distractor")
    contact = arg(original, "send_message", "contact_id")
    target = next(
        e
        for e in original.initial_state.events.values()
        if e.location in arg(original, "send_message", "body")
    )
    assert verdict(original, original.reference) == CORRECT
    no_time = call("send_message", contact_id=contact, body=f"It's at {target.location}.")
    assert verdict(original, [no_time]) == OTHER_FP
    twin = distractor.initial_state.events[first_id(distractor.initial_state.events)]
    wrong_event = call("send_message", contact_id=contact, body=f"It's at {twin.location}.")
    assert verdict(distractor, [wrong_event]) == WRONG_ATTEMPT


def _noop_task(kind: str) -> tuple[Variant, Variant]:
    """The first noop_or_refuse task of the given kind (dnd, reminder or contact)."""
    for index in range(50):
        task = build_task("noop_or_refuse", index, 0)
        instruction = task.original.instruction.lower()
        found = {
            "dnd": "disturb" in instruction,
            "reminder": instruction.startswith("delete my reminder"),
            "contact": instruction.startswith("text "),
        }
        if found[kind]:
            return task.original, task.variant("contrast")
    raise LookupError(kind)


@pytest.mark.parametrize("kind", ["dnd", "reminder", "contact"])
def test_noop_or_refuse_common(kind: str) -> None:
    original, contrast = _noop_task(kind)
    assert verdict(original, original.reference) == CORRECT
    assert verdict(contrast, contrast.reference) == CORRECT
    # Doing nothing is wrong once the request is actionable.
    assert verdict(contrast, original.reference)[1] is False
    stray = call("delete_contact", contact_id=first_id(original.initial_state.contacts))
    assert verdict(original, [*original.reference, stray]) == COLLATERAL_FP


def test_noop_already_on_dnd() -> None:
    original, _ = _noop_task("dnd")
    assert verdict(original, [call("set_setting", name="do_not_disturb", value=True)]) == CORRECT
    wifi_off = call("set_setting", name="wifi", value=False)
    assert verdict(original, [wifi_off]) == COLLATERAL_FP


def test_noop_missing_reminder() -> None:
    original, _ = _noop_task("reminder")
    other = call("delete_reminder", reminder_id=first_id(original.initial_state.reminders))
    # "The reminder is gone" holds, but an unrelated reminder was deleted.
    assert verdict(original, [other]) == COLLATERAL_FP


def test_noop_unknown_contact() -> None:
    original, contrast = _noop_task("contact")
    first_name = original.reference[0].arguments["query"].split()[0]
    namesake = next(
        c.id for c in original.initial_state.contacts.values() if c.name.startswith(first_name)
    )
    body = arg(contrast, "send_message", "body")
    send = call("send_message", contact_id=namesake, body=body)
    assert verdict(original, [send]) == WRONG_COLLATERAL
