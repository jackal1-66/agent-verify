"""Typed records that make up the simulated personal-assistant world."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime


class Record(BaseModel):
    """Base for all world records. Unknown fields are rejected when loading a state."""

    model_config = ConfigDict(extra="forbid")


class Contact(Record):
    id: str
    name: str
    phone: str | None = None
    email: str | None = None
    relationship: str | None = None


class Event(Record):
    id: str
    title: str
    start: NaiveDatetime
    end: NaiveDatetime
    location: str | None = None


class Message(Record):
    id: str
    contact_id: str
    body: str
    sent_at: NaiveDatetime
    direction: Literal["incoming", "outgoing"]


class Reminder(Record):
    id: str
    title: str
    due: NaiveDatetime | None = None
    completed: bool = False


class Settings(Record):
    airplane_mode: bool = False
    wifi: bool = True
    do_not_disturb: bool = False
    low_power_mode: bool = False
    ringer_volume: int = Field(default=50, ge=0, le=100)


class World(Record):
    """The complete state of the simulated device.

    Collections are dicts keyed by record id. Their insertion order is the order in which
    unsorted tools (contact search, reminder listing) return records, so reordering a dict
    changes what the agent sees without changing what the state means.
    """

    now: NaiveDatetime
    contacts: dict[str, Contact] = Field(default_factory=dict)
    events: dict[str, Event] = Field(default_factory=dict)
    messages: dict[str, Message] = Field(default_factory=dict)
    reminders: dict[str, Reminder] = Field(default_factory=dict)
    settings: Settings = Field(default_factory=Settings)
    next_id: int = 1

    def new_id(self, prefix: str) -> str:
        """Return a fresh record id. Deterministic: depends only on how many ids were issued."""
        record_id = f"{prefix}_new{self.next_id}"
        self.next_id += 1
        return record_id

    def snapshot(self) -> "World":
        return self.model_copy(deep=True)
