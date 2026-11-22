"""Move an existing event to a new time, keeping its duration.

Distractor: an event with the same title on another day. A delete-and-recreate satisfies the
outcome check but not the strict one (the event's identity is lost).
"""

import random
from datetime import datetime, time, timedelta

from agent_verify.tasks.families.common import variant_with
from agent_verify.tasks.schema import ExpectedDiff, Variant
from agent_verify.tasks.worldgen import (
    LOCATIONS,
    WorldBuilder,
    add,
    call,
    clear_events,
    contains,
    day_phrase,
    eq,
    exists,
    iso,
    modified,
    time_phrase,
)


def build(rng: random.Random) -> list[Variant]:
    builder = WorldBuilder(rng)
    world = builder.base_world()
    title = builder.title()
    phrase, day = day_phrase(rng, world.now.date())
    hour = rng.randint(9, 15)
    start = datetime.combine(day, time(hour, rng.choice([0, 30])))
    minutes = rng.choice([30, 60, 90])
    mode = rng.randrange(3)
    new_hour = rng.choice([h for h in range(9, 17) if h != hour])
    if mode == 0:
        new_start = datetime.combine(day, time(new_hour, 0))
        change = f"to {time_phrase(new_start.time())} the same day"
    elif mode == 1:
        days = rng.choice([1, 2])
        new_start = start + timedelta(days=days)
        change = f"back by {'one day' if days == 1 else 'two days'}, same time"
    else:
        new_start = datetime.combine(day + timedelta(days=1), time(new_hour, 0))
        change = f"to {time_phrase(new_start.time())} on the following day"
    duration = timedelta(minutes=minutes)
    for slot in (start, new_start):
        clear_events(world, slot - timedelta(hours=1), slot + duration + timedelta(hours=1))
    target = builder.event(title, start, minutes, rng.choice(LOCATIONS))
    add(world, target)
    verb = "Push" if mode == 1 else "Move"
    original = Variant(
        name="original",
        kind="original",
        instruction=f"{verb} the {title} I have {phrase} {change}.",
        initial_state=world,
        outcome=[exists("events", title=contains(title), start=eq(iso(new_start)))],
        expected=ExpectedDiff(
            required=[
                modified(
                    "events",
                    target.id,
                    start=eq(iso(new_start)),
                    end=eq(iso(new_start + duration)),
                )
            ]
        ),
        reference=[
            call("list_events", start_date=iso(day), end_date=iso(day)),
            call(
                "update_event",
                event_id=target.id,
                start=iso(new_start),
                end=iso(new_start + duration),
            ),
        ],
    )
    twin = world.snapshot()
    add(twin, builder.event(title, start + timedelta(days=7), minutes, target.location), first=True)
    return [original, variant_with(original, "distractor", "invariant", twin)]
