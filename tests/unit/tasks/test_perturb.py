import calendar
import random
from datetime import date, datetime

from agent_verify.tasks.generate import build_task
from agent_verify.tasks.perturb import date_shift, month_end_shift, rename, reorder, repeat


def test_repeat_is_identical_apart_from_name() -> None:
    original = build_task("message_contact", 1, 0).original
    copy = repeat(original)
    assert (copy.name, copy.kind) == ("repeat", "control")
    assert copy.model_dump(exclude={"name", "kind"}) == original.model_dump(
        exclude={"name", "kind"}
    )


def test_reorder_reverses_every_collection() -> None:
    original = build_task("reminder_cleanup", 1, 0).original
    reordered = reorder(original).initial_state
    assert list(reordered.contacts) == list(reversed(original.initial_state.contacts))
    assert list(reordered.reminders) == list(reversed(original.initial_state.reminders))
    assert reordered == original.initial_state  # same records; dict equality ignores order


def test_rename_is_consistent_across_state_instruction_and_reference() -> None:
    original = build_task("forward_event_details", 1, 0).original
    renamed = rename(original, random.Random(1))
    old_name = original.reference[0].arguments["query"]
    new_name = renamed.reference[0].arguments["query"]
    assert old_name != new_name
    assert old_name in original.instruction and new_name in renamed.instruction
    names = {c.name for c in renamed.initial_state.contacts.values()}
    assert new_name in names
    assert not names & {c.name for c in original.initial_state.contacts.values()}


def test_rename_keeps_hyphenated_lookalikes_lookalike() -> None:
    task = build_task("message_contact", 0, 0)
    distractor = task.variant("distractor")
    renamed = rename(distractor, random.Random(0))
    names = [c.name for c in renamed.initial_state.contacts.values()]
    target = renamed.reference[0].arguments["query"]
    assert any(n.startswith(target + "-") for n in names)


def test_month_end_shift_keeps_weekday_and_reaches_month_end() -> None:
    original = build_task("schedule_event", 2, 0).original
    today = original.initial_state.now.date()
    for seed in range(20):
        days = month_end_shift(today, random.Random(seed))
        assert days % 7 == 0 and days != 0
    shifted = date_shift(original, random.Random(0))
    now = shifted.initial_state.now
    assert now.weekday() == original.initial_state.now.weekday()
    assert now.day >= calendar.monthrange(now.year, now.month)[1] - 1
    delta = now - original.initial_state.now
    created = shifted.reference[-1].arguments["start"]
    before = datetime.fromisoformat(original.reference[-1].arguments["start"])
    assert created == (before + delta).isoformat()


def test_month_end_shift_reaches_december_often() -> None:
    today = build_task("schedule_event", 2, 0).original.initial_state.now.date()
    targets = [
        date.fromordinal(today.toordinal() + month_end_shift(today, random.Random(s)))
        for s in range(200)
    ]
    decembers = sum(t.month == 12 for t in targets)
    assert 60 < decembers < 140
