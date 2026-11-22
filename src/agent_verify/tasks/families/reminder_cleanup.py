"""Delete every completed reminder and nothing else.

Distractor: an open reminder with the same title as a completed one. Contrast: completion is
swapped (the completed reminders are open and the open ones completed), so a different set must
be deleted.
"""

import random
from datetime import datetime, time, timedelta

from agent_verify.env.records import Reminder
from agent_verify.tasks.families.common import variant_with
from agent_verify.tasks.schema import ExpectedDiff, Variant
from agent_verify.tasks.worldgen import (
    REMINDER_TASKS,
    WorldBuilder,
    absent,
    add,
    call,
    eq,
    removed,
)

TEMPLATES = [
    "Delete all my completed reminders.",
    "Clear out the reminders I've already finished.",
    "Remove every reminder that's marked as done.",
]


def build(rng: random.Random) -> list[Variant]:
    builder = WorldBuilder(rng)
    world = builder.base_world()
    done = []
    for task, _ in rng.sample(REMINDER_TASKS[8:], rng.randint(2, 3)):
        due = datetime.combine(world.now.date() - timedelta(days=rng.randint(1, 9)), time(9))
        reminder = Reminder(
            id=builder.new_id("r"), title=task.capitalize(), due=due, completed=True
        )
        done.append(reminder)
        add(world, reminder, first=rng.random() < 0.5)
    listing = call("list_reminders", include_completed=True)
    original = Variant(
        name="original",
        kind="original",
        instruction=rng.choice(TEMPLATES),
        initial_state=world,
        outcome=[absent("reminders", completed=eq(True))],
        expected=ExpectedDiff(required=[removed("reminders", r.id) for r in done]),
        reference=[listing, *(call("delete_reminder", reminder_id=r.id) for r in done)],
    )
    swapped = world.snapshot()
    for key, reminder in swapped.reminders.items():
        swapped.reminders[key] = reminder.model_copy(update={"completed": not reminder.completed})
    now_done = [r for r in swapped.reminders.values() if r.completed]
    lookalike = world.snapshot()
    twin = Reminder(id=builder.new_id("r"), title=done[0].title, due=world.now + timedelta(days=3))
    add(lookalike, twin, first=True)
    return [
        original,
        variant_with(original, "distractor", "invariant", lookalike),
        variant_with(
            original,
            "contrast",
            "contrast",
            swapped,
            expected=ExpectedDiff(required=[removed("reminders", r.id) for r in now_done]),
            reference=[listing, *(call("delete_reminder", reminder_id=r.id) for r in now_done)],
        ),
    ]
