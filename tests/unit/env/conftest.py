from datetime import datetime
from typing import Any

import pytest

from agent_verify.env.records import Contact, Event, Message, Reminder, World
from agent_verify.env.toolbox import default_registry
from agent_verify.env.tools import ToolRegistry, ToolResult


@pytest.fixture
def world() -> World:
    return World(
        now=datetime(2026, 12, 31, 10, 0),
        contacts={
            "c1": Contact(id="c1", name="Ana Ruiz", phone="+1 555 0101", relationship="sister"),
            "c2": Contact(
                id="c2",
                name="Ana Ruiz-Ortega",
                phone="+1 555 0102",
                email="ana.ortega@example.com",
                relationship="dentist",
            ),
            "c3": Contact(id="c3", name="Ben Okafor", email="ben@example.com"),
        },
        events={
            "e1": Event(
                id="e1",
                title="Dentist",
                start=datetime(2026, 12, 31, 14, 0),
                end=datetime(2026, 12, 31, 15, 0),
            ),
            "e2": Event(
                id="e2",
                title="Team sync",
                start=datetime(2027, 1, 2, 9, 0),
                end=datetime(2027, 1, 2, 10, 0),
                location="Room 4",
            ),
        },
        messages={
            "m1": Message(
                id="m1",
                contact_id="c1",
                body="See you tomorrow?",
                sent_at=datetime(2026, 12, 30, 18, 0),
                direction="incoming",
            ),
        },
        reminders={
            "r1": Reminder(id="r1", title="Buy milk"),
            "r2": Reminder(id="r2", title="Pay rent", completed=True),
        },
    )


@pytest.fixture(scope="session")
def registry() -> ToolRegistry:
    return default_registry()


@pytest.fixture
def call(world: World, registry: ToolRegistry) -> Any:
    """Call a tool on the `world` fixture through the registry, as an agent would."""

    def _call(tool: str, /, **arguments: Any) -> ToolResult:
        return registry.call(world, tool, arguments)

    return _call
