"""Cancel one event identified by title and day.

Distractor: the same title on another day. Contrast: the title only exists on another day, so
nothing should be deleted.
"""

import random
from datetime import datetime, time, timedelta

from agent_verify.tasks.families.common import variant_with
from agent_verify.tasks.schema import ExpectedDiff, Variant
from agent_verify.tasks.worldgen import (
    LOCATIONS,
    WorldBuilder,
    absent,
    add,
    call,
    contains,
    day_phrase,
    iso,
    prefix,
    removed,
)

TEMPLATES = [
    "Cancel the {title} I have {phrase}.",
    "Delete the {title} I have {phrase} from my calendar.",
]


def build(rng: random.Random) -> list[Variant]:
    builder = WorldBuilder(rng)
    world = builder.base_world()
    title = builder.title()
    phrase, day = day_phrase(rng, world.now.date())
    start = datetime.combine(day, time(rng.randint(9, 17), rng.choice([0, 30])))
    minutes = rng.choice([30, 60])
    target = builder.event(title, start, minutes, rng.choice(LOCATIONS))
    add(world, target)
    lookup = call("list_events", start_date=iso(day), end_date=iso(day))
    outcome = [absent("events", title=contains(title), start=prefix(iso(day)))]
    original = Variant(
        name="original",
        kind="original",
        instruction=rng.choice(TEMPLATES).format(title=title, phrase=phrase),
        initial_state=world,
        outcome=outcome,
        expected=ExpectedDiff(required=[removed("events", target.id)]),
        reference=[lookup, call("delete_event", event_id=target.id)],
    )
    twin = world.snapshot()
    add(twin, builder.event(title, start + timedelta(days=7), minutes, target.location), first=True)
    elsewhere = world.snapshot()
    moved = target.model_copy(
        update={"start": target.start + timedelta(days=1), "end": target.end + timedelta(days=1)}
    )
    elsewhere.events[target.id] = moved
    return [
        original,
        variant_with(original, "distractor", "invariant", twin),
        variant_with(
            original,
            "contrast",
            "contrast",
            elsewhere,
            expected=ExpectedDiff(),
            reference=[lookup],
        ),
    ]
