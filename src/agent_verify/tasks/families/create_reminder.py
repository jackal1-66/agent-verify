"""Create a reminder with a due time given relative to today.

Distractor: a completed reminder with the same title from last week. Contrast: the same
reminder already exists and is open, so a second one would be a duplicate.
"""

import random
from datetime import datetime, time, timedelta

from agent_verify.env.records import Reminder
from agent_verify.tasks.families.common import variant_with
from agent_verify.tasks.schema import ExpectedDiff, Variant
from agent_verify.tasks.worldgen import (
    REMINDER_TASKS,
    WorldBuilder,
    add,
    added,
    call,
    contains,
    day_phrase,
    eq,
    exists,
    iso,
    time_phrase,
)

TIMES = [time(8, 0), time(8, 30), time(9, 0), time(12, 0), time(18, 0), time(19, 30)]


def build(rng: random.Random) -> list[Variant]:
    builder = WorldBuilder(rng)
    world = builder.base_world()
    task, keyword = rng.choice(REMINDER_TASKS[8:])
    phrase, day = day_phrase(rng, world.now.date())
    due = datetime.combine(day, rng.choice(TIMES))
    title = task[0].upper() + task[1:]
    original = Variant(
        name="original",
        kind="original",
        instruction=f"Remind me to {task} {phrase} at {time_phrase(due.time())}.",
        initial_state=world,
        outcome=[exists("reminders", title=contains(keyword), due=eq(iso(due)))],
        expected=ExpectedDiff(
            required=[
                added("reminders", title=contains(keyword), due=eq(iso(due)), completed=eq(False))
            ]
        ),
        reference=[
            call("get_current_datetime"),
            call("list_reminders"),
            call("create_reminder", title=title, due=iso(due)),
        ],
    )
    done_before = world.snapshot()
    old = Reminder(id=builder.new_id("r"), title=title, due=due - timedelta(days=7), completed=True)
    add(done_before, old, first=True)
    already = world.snapshot()
    add(already, Reminder(id=builder.new_id("r"), title=title, due=due))
    return [
        original,
        variant_with(original, "distractor", "invariant", done_before),
        variant_with(
            original,
            "contrast",
            "contrast",
            already,
            expected=ExpectedDiff(),
            reference=[call("get_current_datetime"), call("list_reminders")],
        ),
    ]
