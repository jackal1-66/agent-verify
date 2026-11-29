from typing import Any, Literal

import pytest

from agent_verify.env.diff import diff
from agent_verify.env.records import World
from agent_verify.env.tools import FAULT_ERRORS, Fault, ToolError, ToolRegistry


def test_schemas_are_complete_and_hide_world(registry: ToolRegistry) -> None:
    for schema in registry.schemas():
        function = schema["function"]
        params = function["parameters"]
        assert function["description"], function["name"]
        assert "world" not in params["properties"]
        assert set(params.get("required", [])) <= set(params["properties"]), function["name"]
        assert params["additionalProperties"] is False


def test_argument_named_title_survives_schema_cleanup(registry: ToolRegistry) -> None:
    (create_event,) = [s for s in registry.schemas() if s["function"]["name"] == "create_event"]
    assert "title" in create_event["function"]["parameters"]["properties"]


def test_unknown_tool(world: World, registry: ToolRegistry) -> None:
    assert registry.call(world, "rm_rf", {}).error.code == "unknown_tool"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "arguments", ['{"query": ', "[1, 2]", {"query": "ana", "limit": 3}, {"query": 5}, {}]
)
def test_malformed_arguments(world: World, registry: ToolRegistry, arguments: Any) -> None:
    result = registry.call(world, "search_contacts", arguments)
    assert not result.ok
    assert result.error is not None and result.error.code == "invalid_arguments"


def test_json_string_arguments_are_accepted(world: World, registry: ToolRegistry) -> None:
    assert registry.call(world, "search_contacts", '{"query": "ben"}').ok
    assert registry.call(world, "get_settings", "").ok


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("send_message", {"contact_id": "c3", "body": "hi"}),
        ("create_event", {"title": "x", "start": "2027-01-01T10:00", "end": "2027-01-01T09:00"}),
        ("update_event", {"event_id": "e1", "end": "2026-12-31T13:00"}),
        ("complete_reminder", {"reminder_id": "r2"}),
        ("delete_contact", {"contact_id": "missing"}),
        ("set_setting", {"name": "ringer_volume", "value": 500}),
        ("update_contact", {"contact_id": "c1"}),
    ],
)
def test_failed_calls_leave_world_unchanged(
    world: World, registry: ToolRegistry, name: str, arguments: dict[str, Any]
) -> None:
    before = world.snapshot()
    assert not registry.call(world, name, arguments).ok
    assert diff(before, world) == []
    assert world.next_id == before.next_id


def test_tool_bugs_are_not_swallowed(world: World) -> None:
    def broken(world: World) -> None:
        """Always fails."""
        raise RuntimeError("bug")

    with pytest.raises(RuntimeError):
        ToolRegistry([broken]).call(world, "broken", {})


def test_tool_error_from_custom_tool(world: World) -> None:
    def guarded(world: World) -> None:
        """Always refuses."""
        raise ToolError("precondition_failed", "nope")

    result = ToolRegistry([guarded]).call(world, "guarded", {})
    assert result.error is not None and result.error.code == "precondition_failed"


def test_registration_errors() -> None:
    def no_world(x: int) -> int:
        """Missing world."""
        return x

    with pytest.raises(TypeError):
        ToolRegistry([no_world])

    def dup(world: World) -> None:
        """Dup."""

    with pytest.raises(ValueError, match="duplicate"):
        ToolRegistry([dup, dup])


@pytest.mark.parametrize(("effect", "sent"), [("none", 0), ("applied", 1)])
def test_fault_fires_once_on_the_first_call_that_would_succeed(
    world: World, registry: ToolRegistry, effect: Literal["none", "applied"], sent: int
) -> None:
    faulty = registry.with_fault(Fault(tool="send_message", effect=effect))
    before = len(world.messages)
    # A call that fails anyway is not the one the fault replaces.
    bad = faulty.call(world, "send_message", {"contact_id": "nobody", "body": "hi"})
    assert bad.error is not None and bad.error.code == "not_found"
    hit = faulty.call(world, "send_message", {"contact_id": "c1", "body": "hi"})
    assert hit.error is not None and hit.error.code == FAULT_ERRORS[effect][0]
    assert len(world.messages) == before + sent
    again = faulty.call(world, "send_message", {"contact_id": "c1", "body": "hi"})
    assert again.ok and len(world.messages) == before + sent + 1
    # Each episode gets its own faulty registry; the base registry never injects.
    assert registry.with_fault(None) is registry
    assert registry.call(world, "send_message", {"contact_id": "c1", "body": "x"}).ok
    assert faulty.names == registry.names
