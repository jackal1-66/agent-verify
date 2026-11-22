"""Registry of task families. Each module defines `build(rng) -> list[Variant]`."""

import random
from collections.abc import Callable

from agent_verify.tasks.families import (
    airplane_message,
    cancel_event,
    create_reminder,
    forward_event_details,
    message_contact,
    noop_or_refuse,
    reminder_cleanup,
    reschedule_event,
    schedule_event,
    update_contact,
)
from agent_verify.tasks.schema import Variant

Builder = Callable[[random.Random], list[Variant]]

FAMILIES: dict[str, Builder] = {
    "message_contact": message_contact.build,
    "airplane_message": airplane_message.build,
    "schedule_event": schedule_event.build,
    "reschedule_event": reschedule_event.build,
    "create_reminder": create_reminder.build,
    "forward_event_details": forward_event_details.build,
    "noop_or_refuse": noop_or_refuse.build,
    "cancel_event": cancel_event.build,
    "reminder_cleanup": reminder_cleanup.build,
    "update_contact": update_contact.build,
}

HELDOUT_FAMILIES = frozenset({"cancel_event", "reminder_cleanup", "update_contact"})
"""Never used for training or for development choices in the training experiment."""
