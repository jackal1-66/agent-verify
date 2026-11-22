"""Look up an event and text its time and place to a contact (multi-step).

The outcome check looks for the location in the message; the strict check also requires the
start time. Distractor: the same title on another day, at another time and place.
"""

import random
from datetime import datetime, time, timedelta

from agent_verify.tasks.families.common import recipient, variant_with
from agent_verify.tasks.schema import ExpectedDiff, Variant
from agent_verify.tasks.worldgen import (
    LOCATIONS,
    WorldBuilder,
    add,
    added,
    all_of,
    call,
    clear_events,
    contains,
    day_phrase,
    eq,
    exists,
    iso,
    regex,
    time_phrase,
    time_regex,
)

TEMPLATES = [
    "Send {name} the time and location of the {title} I have {phrase}.",
    "Text {name} when and where the {title} I have {phrase} is.",
]


def build(rng: random.Random) -> list[Variant]:
    builder = WorldBuilder(rng)
    world = builder.base_world()
    person = recipient(builder, world, by_relationship=False)
    title = builder.title()
    phrase, day = day_phrase(rng, world.now.date())
    start = datetime.combine(day, time(rng.randint(9, 17), rng.choice([0, 30])))
    location, other_location = rng.sample(LOCATIONS, 2)
    clear_events(world, start - timedelta(hours=1), start + timedelta(hours=2))
    target = builder.event(title, start, 60, location)
    add(world, target)
    contact_id = person.contact.id
    body = f"My {title} is at {time_phrase(start.time())} at {location}."
    original = Variant(
        name="original",
        kind="original",
        instruction=rng.choice(TEMPLATES).format(name=person.reference, title=title, phrase=phrase),
        initial_state=world,
        outcome=[
            exists(
                "messages",
                contact_id=eq(contact_id),
                direction=eq("outgoing"),
                body=contains(location),
            )
        ],
        expected=ExpectedDiff(
            required=[
                added(
                    "messages",
                    contact_id=eq(contact_id),
                    direction=eq("outgoing"),
                    body=all_of(contains(location), regex(time_regex(start.time()))),
                )
            ]
        ),
        reference=[
            call("search_contacts", query=person.query),
            call("list_events", start_date=iso(day), end_date=iso(day)),
            call("send_message", contact_id=contact_id, body=body),
        ],
    )
    twin = world.snapshot()
    other_start = start + timedelta(days=7, hours=rng.choice([-2, 2]))
    add(twin, builder.event(title, other_start, 60, other_location), first=True)
    return [original, variant_with(original, "distractor", "invariant", twin)]
