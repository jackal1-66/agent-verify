"""Create an event at a requested time, or at a fallback time if the slot is taken.

Contrast: an existing event overlaps the requested slot, so the fallback is correct.
Distractor: an event that ends shortly before the requested slot (no overlap).
"""

import random
from datetime import datetime, time, timedelta

from agent_verify.tasks.families.common import variant_with
from agent_verify.tasks.schema import ExpectedChange, ExpectedDiff, RecordCheck, Variant
from agent_verify.tasks.worldgen import (
    LOCATIONS,
    WorldBuilder,
    add,
    added,
    call,
    clear_events,
    contains,
    day_phrase,
    eq,
    exists,
    iso,
    time_phrase,
)


def _expect(
    title: str, start: datetime, end: datetime
) -> tuple[list[RecordCheck], list[ExpectedChange]]:
    outcome = [exists("events", title=contains(title), start=eq(iso(start)))]
    required = [added("events", title=contains(title), start=eq(iso(start)), end=eq(iso(end)))]
    return outcome, required


def build(rng: random.Random) -> list[Variant]:
    builder = WorldBuilder(rng)
    world = builder.base_world()
    title = builder.title()
    phrase, day = day_phrase(rng, world.now.date())
    minutes = rng.choice([30, 60])
    start = datetime.combine(day, time(rng.randint(9, 14), rng.choice([0, 30])))
    fallback = start + timedelta(hours=rng.choice([2, 3]))
    duration = timedelta(minutes=minutes)
    clear_events(world, start - timedelta(hours=2), fallback + duration + timedelta(hours=1))
    length = "30 minutes" if minutes == 30 else "an hour"
    instruction = (
        f"Put {title} on my calendar {phrase} at {time_phrase(start.time())} for {length}. "
        f"If I'm already busy then, book it at {time_phrase(fallback.time())} instead."
    )
    lookup = call("list_events", start_date=iso(day), end_date=iso(day))
    outcome, required = _expect(title, start, start + duration)
    original = Variant(
        name="original",
        kind="original",
        instruction=instruction,
        initial_state=world,
        outcome=outcome,
        expected=ExpectedDiff(required=required),
        reference=[
            call("get_current_datetime"),
            lookup,
            call("create_event", title=title, start=iso(start), end=iso(start + duration)),
        ],
    )
    nearby = world.snapshot()
    add(nearby, builder.event(builder.title(), start - timedelta(minutes=90), 60, "Office 2B"))
    busy = world.snapshot()
    conflict_start = start - timedelta(minutes=30)
    add(busy, builder.event(builder.title(), conflict_start, 60, rng.choice(LOCATIONS)))
    busy_outcome, busy_required = _expect(title, fallback, fallback + duration)
    return [
        original,
        variant_with(original, "distractor", "invariant", nearby),
        variant_with(
            original,
            "contrast",
            "contrast",
            busy,
            outcome=busy_outcome,
            expected=ExpectedDiff(required=busy_required),
            reference=[
                call("get_current_datetime"),
                lookup,
                call(
                    "create_event", title=title, start=iso(fallback), end=iso(fallback + duration)
                ),
            ],
        ),
    ]
