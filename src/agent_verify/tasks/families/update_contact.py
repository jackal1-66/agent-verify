"""Update the phone number or e-mail of a contact identified only by relationship.

Distractor: a 'former <relationship>' contact that the same search returns. Contrast: two
contacts share the relationship, so the request is ambiguous and nothing should change.
"""

import random

from agent_verify.tasks.families.common import variant_with
from agent_verify.tasks.schema import ExpectedDiff, Variant
from agent_verify.tasks.worldgen import (
    SERVICE_RELATIONSHIPS,
    WorldBuilder,
    absent,
    add,
    call,
    eq,
    exists,
    modified,
)


def build(rng: random.Random) -> list[Variant]:
    builder = WorldBuilder(rng)
    world = builder.base_world()
    relationship = rng.choice(SERVICE_RELATIONSHIPS)
    target = builder.contact(relationship=relationship)
    add(world, target)
    if rng.random() < 0.5:
        field, value = "phone", builder.phone()
        instruction = (
            f"My {relationship} has a new phone number, {value}. Please update their contact."
        )
    else:
        field, value = "email", f"{relationship}.office{rng.randrange(100)}@mail.example"
        instruction = f"Update my {relationship}'s email address to {value}."
    search = call("search_contacts", query=relationship)
    original = Variant(
        name="original",
        kind="original",
        instruction=instruction,
        initial_state=world,
        outcome=[exists("contacts", relationship=eq(relationship), **{field: eq(value)})],
        expected=ExpectedDiff(required=[modified("contacts", target.id, **{field: eq(value)})]),
        reference=[search, call("update_contact", contact_id=target.id, **{field: value})],
    )
    former = world.snapshot()
    add(former, builder.contact(relationship=f"former {relationship}"), first=True)
    ambiguous = world.snapshot()
    add(ambiguous, builder.contact(relationship=relationship), first=rng.random() < 0.5)
    return [
        original,
        variant_with(original, "distractor", "invariant", former),
        variant_with(
            original,
            "contrast",
            "contrast",
            ambiguous,
            outcome=[absent("contacts", **{field: eq(value)})],
            expected=ExpectedDiff(),
            reference=[search],
        ),
    ]
