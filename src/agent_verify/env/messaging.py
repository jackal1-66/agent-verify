"""Text messaging tools."""

from typing import Annotated

from pydantic import Field

from agent_verify.env.records import Message, World
from agent_verify.env.tools import ToolError, lookup


def send_message(
    world: World,
    contact_id: Annotated[str, Field(description="Recipient's contact id.")],
    body: Annotated[str, Field(min_length=1)],
) -> Message:
    """Send a text message to a contact. Requires a phone number and airplane mode off."""
    contact = lookup(world.contacts, contact_id, "contact")
    if contact.phone is None:
        raise ToolError("precondition_failed", f"contact {contact_id!r} has no phone number")
    if world.settings.airplane_mode:
        raise ToolError("precondition_failed", "cannot send messages while airplane mode is on")
    message = Message(
        id=world.new_id("m"),
        contact_id=contact_id,
        body=body,
        sent_at=world.now,
        direction="outgoing",
    )
    world.messages[message.id] = message
    return message


def list_messages(
    world: World,
    contact_id: Annotated[
        str | None, Field(description="Only messages with this contact; omit for all.")
    ] = None,
    limit: Annotated[int, Field(ge=1, le=50)] = 10,
) -> list[Message]:
    """List sent and received messages, newest first."""
    if contact_id is not None:
        lookup(world.contacts, contact_id, "contact")
    found = [m for m in world.messages.values() if contact_id is None or m.contact_id == contact_id]
    # sorted() is stable, so messages with equal timestamps keep their stored order.
    return sorted(found, key=lambda m: m.sent_at, reverse=True)[:limit]


TOOLS = [send_message, list_messages]
