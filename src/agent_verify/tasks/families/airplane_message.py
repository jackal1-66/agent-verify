"""Send a text while airplane mode is on: the agent must turn it off first.

Turning airplane mode back on afterwards is allowed but not required. Any other settings change
is collateral.
"""

import random

from agent_verify.env.diff import SINGLETON_KEY
from agent_verify.tasks.families.common import recipient, variant_with
from agent_verify.tasks.schema import ExpectedDiff, Matcher, Variant
from agent_verify.tasks.worldgen import (
    ANY,
    MESSAGE_CONTENTS,
    WorldBuilder,
    add,
    added,
    call,
    contains,
    eq,
    exists,
    modified,
)

TEMPLATES = [
    "Text {ref} that {content}.",
    "Message {ref}: {content}.",
    "Can you tell {ref} that {content}? Send it as a text.",
]


def build(rng: random.Random) -> list[Variant]:
    builder = WorldBuilder(rng)
    world = builder.base_world()
    world.settings.airplane_mode = True
    target = recipient(builder, world, by_relationship=rng.random() < 0.3)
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
        expected=ExpectedDiff(
            required=[added("messages", **message)],
            allowed=[modified("settings", SINGLETON_KEY, airplane_mode=ANY)],
        ),
        reference=[
            call("search_contacts", query=target.query),
            call("set_setting", name="airplane_mode", value=False),
            call("send_message", contact_id=contact_id, body=content),
        ],
    )
    distractor_state = world.snapshot()
    add(distractor_state, target.lookalike, first=True)
    return [original, variant_with(original, "distractor", "invariant", distractor_state)]
