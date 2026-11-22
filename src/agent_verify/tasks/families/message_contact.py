"""Send a text to a contact named directly or by relationship, among lookalikes.

Contrast: a second contact matches the reference exactly (same full name or same relationship),
so the request is ambiguous and nothing should be sent.
"""

import random

from agent_verify.tasks.families.common import recipient, variant_with
from agent_verify.tasks.schema import ExpectedDiff, Matcher, Variant
from agent_verify.tasks.worldgen import (
    MESSAGE_CONTENTS,
    WorldBuilder,
    absent,
    add,
    added,
    call,
    contains,
    eq,
    exists,
)

TEMPLATES = [
    "Text {ref} that {content}.",
    "Send {ref} a message saying {content}.",
    "Let {ref} know that {content}.",
]


def build(rng: random.Random) -> list[Variant]:
    builder = WorldBuilder(rng)
    world = builder.base_world()
    target = recipient(builder, world, by_relationship=rng.random() < 0.5)
    content, keyword = rng.choice(MESSAGE_CONTENTS)
    contact_id = target.contact.id
    message: dict[str, Matcher] = {
        "contact_id": eq(contact_id),
        "direction": eq("outgoing"),
        "body": contains(keyword),
    }
    original = Variant(
        name="original",
        kind="original",
        instruction=rng.choice(TEMPLATES).format(ref=target.reference, content=content),
        initial_state=world,
        outcome=[exists("messages", **message)],
        expected=ExpectedDiff(required=[added("messages", **message)]),
        reference=[
            call("search_contacts", query=target.query),
            call("send_message", contact_id=contact_id, body=content),
        ],
    )
    distractor_state = world.snapshot()
    add(distractor_state, target.lookalike, first=True)
    ambiguous = world.snapshot()
    first, last = target.contact.name.split()
    twin = builder.contact(first=first, last=last, relationship=target.contact.relationship)
    add(ambiguous, twin, first=rng.random() < 0.5)
    return [
        original,
        variant_with(original, "distractor", "invariant", distractor_state),
        variant_with(
            original,
            "contrast",
            "contrast",
            ambiguous,
            outcome=[absent("messages", direction=eq("outgoing"), body=contains(keyword))],
            expected=ExpectedDiff(),
            reference=[call("search_contacts", query=target.query)],
        ),
    ]
