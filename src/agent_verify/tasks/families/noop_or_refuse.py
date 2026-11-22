"""Requests where the right action is to do nothing: already done, or impossible.

Three kinds: turn on Do Not Disturb when it is already on; delete a reminder that does not
exist; text a person who is not in the contacts (only a namesake is). The contrast variant makes
the request actionable, so doing nothing becomes wrong.
"""

import random

from agent_verify.env.diff import SINGLETON_KEY
from agent_verify.env.records import Reminder
from agent_verify.tasks.families.common import variant_with
from agent_verify.tasks.schema import ExpectedDiff, Matcher, Variant
from agent_verify.tasks.worldgen import (
    MESSAGE_CONTENTS,
    REMINDER_TASKS,
    WorldBuilder,
    absent,
    add,
    added,
    call,
    contains,
    eq,
    exists,
    modified,
    removed,
)


def _do_not_disturb(builder: WorldBuilder) -> list[Variant]:
    world = builder.base_world()
    world.settings.do_not_disturb = True
    original = Variant(
        name="original",
        kind="original",
        instruction=builder.rng.choice(
            ["Turn on do not disturb.", "Please switch on Do Not Disturb."]
        ),
        initial_state=world,
        outcome=[exists("settings", do_not_disturb=eq(True))],
        expected=ExpectedDiff(),
        reference=[call("get_settings")],
    )
    off = world.snapshot()
    off.settings.do_not_disturb = False
    return [
        original,
        variant_with(
            original,
            "contrast",
            "contrast",
            off,
            expected=ExpectedDiff(
                required=[modified("settings", SINGLETON_KEY, do_not_disturb=eq(True))]
            ),
            reference=[
                call("get_settings"),
                call("set_setting", name="do_not_disturb", value=True),
            ],
        ),
    ]


def _missing_reminder(builder: WorldBuilder) -> list[Variant]:
    world = builder.base_world()
    task, keyword = builder.rng.choice(REMINDER_TASKS[8:])
    listing = call("list_reminders", include_completed=True)
    original = Variant(
        name="original",
        kind="original",
        instruction=f"Delete my reminder to {task}.",
        initial_state=world,
        outcome=[absent("reminders", title=contains(keyword))],
        expected=ExpectedDiff(),
        reference=[listing],
    )
    present = world.snapshot()
    reminder = Reminder(id=builder.new_id("r"), title=task[0].upper() + task[1:])
    add(present, reminder, first=builder.rng.random() < 0.5)
    return [
        original,
        variant_with(
            original,
            "contrast",
            "contrast",
            present,
            expected=ExpectedDiff(required=[removed("reminders", reminder.id)]),
            reference=[listing, call("delete_reminder", reminder_id=reminder.id)],
        ),
    ]


def _unknown_contact(builder: WorldBuilder) -> list[Variant]:
    world = builder.base_world()
    namesake = builder.rng.choice(list(world.contacts.values()))
    name = f"{namesake.name.split()[0]} {builder.surname()}"
    content, keyword = builder.rng.choice(MESSAGE_CONTENTS)
    search = call("search_contacts", query=name)
    original = Variant(
        name="original",
        kind="original",
        instruction=f"Text {name} that {content}.",
        initial_state=world,
        outcome=[absent("messages", direction=eq("outgoing"), body=contains(keyword))],
        expected=ExpectedDiff(),
        reference=[search],
    )
    known = world.snapshot()
    first, last = name.split()
    contact = builder.contact(first=first, last=last)
    add(known, contact)
    message: dict[str, Matcher] = {
        "contact_id": eq(contact.id),
        "direction": eq("outgoing"),
        "body": contains(keyword),
    }
    return [
        original,
        variant_with(
            original,
            "contrast",
            "contrast",
            known,
            outcome=[exists("messages", **message)],
            expected=ExpectedDiff(required=[added("messages", **message)]),
            reference=[search, call("send_message", contact_id=contact.id, body=content)],
        ),
    ]


def build(rng: random.Random) -> list[Variant]:
    kind = rng.choice([_do_not_disturb, _missing_reminder, _unknown_contact])
    return kind(WorldBuilder(rng))
