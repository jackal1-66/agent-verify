"""Pieces shared by several task families."""

from dataclasses import dataclass
from typing import Any

from agent_verify.env.records import Contact, World
from agent_verify.tasks.schema import Variant, VariantKind
from agent_verify.tasks.worldgen import (
    FAMILY_RELATIONSHIPS,
    SERVICE_RELATIONSHIPS,
    WorldBuilder,
    add,
)


@dataclass
class Recipient:
    contact: Contact
    reference: str
    """How the instruction refers to the contact: a full name or 'my <relationship>'."""
    query: str
    """What the reference trajectory searches for."""
    lookalike: Contact
    """A contact that the same search also returns, used by distractor variants."""


def recipient(builder: WorldBuilder, world: World, *, by_relationship: bool) -> Recipient:
    """Add a target contact to `world`, sometimes preceded or followed by a namesake."""
    rng = builder.rng
    taken = {c.relationship for c in world.contacts.values()}
    if by_relationship:
        pool = [r for r in SERVICE_RELATIONSHIPS + FAMILY_RELATIONSHIPS if r not in taken]
        relationship = rng.choice(pool)
        contact = builder.contact(relationship=relationship)
        reference, query = f"my {relationship}", relationship
        lookalike = builder.contact(relationship=f"{relationship}'s partner")
    else:
        contact = builder.contact()
        reference = query = contact.name
        first, last = contact.name.split()
        lookalike = builder.contact(first=first, last=f"{last}-{builder.surname()}")
    if rng.random() < 0.5:
        # A namesake sharing the first name, before or after the target.
        first = contact.name.split()[0]
        add(world, builder.contact(first=first), first=rng.random() < 0.5)
    add(world, contact)
    return Recipient(contact=contact, reference=reference, query=query, lookalike=lookalike)


def variant_with(
    original: Variant, name: str, kind: VariantKind, state: World, **changes: Any
) -> Variant:
    """A copy of `original` with a different initial state and optionally other fields."""
    return original.model_copy(
        update={"name": name, "kind": kind, "initial_state": state, **changes}, deep=True
    )
