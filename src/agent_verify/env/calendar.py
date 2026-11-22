"""Calendar tools."""

from datetime import date, datetime, time
from typing import Annotated

from pydantic import Field, NaiveDatetime

from agent_verify.env.records import Event, World
from agent_verify.env.tools import ToolError, lookup

EventId = Annotated[str, Field(description="Event id, as returned by list_events.")]
LocalDatetime = Annotated[
    NaiveDatetime, Field(description="Local date and time, e.g. 2026-03-01T14:30:00.")
]


def _check_interval(start: datetime, end: datetime) -> None:
    if end <= start:
        raise ToolError("precondition_failed", "event end must be after its start")


def list_events(
    world: World,
    start_date: Annotated[date, Field(description="First day, e.g. 2026-03-01.")],
    end_date: Annotated[date, Field(description="Last day, inclusive.")],
) -> list[Event]:
    """List events that overlap the given days, sorted by start time."""
    if end_date < start_date:
        raise ToolError("invalid_arguments", "end_date is before start_date")
    window_start = datetime.combine(start_date, time.min)
    window_end = datetime.combine(end_date, time.max)
    found = [e for e in world.events.values() if e.start <= window_end and e.end >= window_start]
    return sorted(found, key=lambda e: (e.start, e.id))


def create_event(
    world: World,
    title: Annotated[str, Field(min_length=1)],
    start: LocalDatetime,
    end: LocalDatetime,
    location: str | None = None,
) -> Event:
    """Create a calendar event. Overlapping events are allowed."""
    _check_interval(start, end)
    event = Event(id=world.new_id("e"), title=title, start=start, end=end, location=location)
    world.events[event.id] = event
    return event


def update_event(
    world: World,
    event_id: EventId,
    title: Annotated[str | None, Field(min_length=1)] = None,
    start: LocalDatetime | None = None,
    end: LocalDatetime | None = None,
    location: str | None = None,
) -> Event:
    """Change fields of an event, e.g. to reschedule it. Fields left out are not changed."""
    event = lookup(world.events, event_id, "event")
    updates = {
        key: value
        for key, value in {"title": title, "start": start, "end": end, "location": location}.items()
        if value is not None
    }
    if not updates:
        raise ToolError("invalid_arguments", "no fields to update")
    updated = event.model_copy(update=updates)
    _check_interval(updated.start, updated.end)
    world.events[event_id] = updated
    return updated


def delete_event(world: World, event_id: EventId) -> Event:
    """Delete an event. Returns the deleted event."""
    lookup(world.events, event_id, "event")
    return world.events.pop(event_id)


TOOLS = [list_events, create_event, update_event, delete_event]
