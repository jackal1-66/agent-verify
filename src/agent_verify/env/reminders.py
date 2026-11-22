"""Reminder tools."""

from typing import Annotated

from pydantic import Field, NaiveDatetime

from agent_verify.env.records import Reminder, World
from agent_verify.env.tools import ToolError, lookup

ReminderId = Annotated[str, Field(description="Reminder id, as returned by list_reminders.")]


def create_reminder(
    world: World,
    title: Annotated[str, Field(min_length=1)],
    due: Annotated[
        NaiveDatetime | None, Field(description="Local date and time, e.g. 2026-03-01T09:00:00.")
    ] = None,
) -> Reminder:
    """Create a reminder, optionally with a due time."""
    reminder = Reminder(id=world.new_id("r"), title=title, due=due)
    world.reminders[reminder.id] = reminder
    return reminder


def list_reminders(world: World, include_completed: bool = False) -> list[Reminder]:
    """List reminders. Completed ones are left out unless include_completed is true."""
    return [r for r in world.reminders.values() if include_completed or not r.completed]


def complete_reminder(world: World, reminder_id: ReminderId) -> Reminder:
    """Mark a reminder as completed."""
    reminder = lookup(world.reminders, reminder_id, "reminder")
    if reminder.completed:
        raise ToolError("precondition_failed", f"reminder {reminder_id!r} is already completed")
    updated = reminder.model_copy(update={"completed": True})
    world.reminders[reminder_id] = updated
    return updated


def delete_reminder(world: World, reminder_id: ReminderId) -> Reminder:
    """Delete a reminder. Returns the deleted reminder."""
    lookup(world.reminders, reminder_id, "reminder")
    return world.reminders.pop(reminder_id)


TOOLS = [create_reminder, list_reminders, complete_reminder, delete_reminder]
