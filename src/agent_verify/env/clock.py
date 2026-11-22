"""Clock tool. The world's time is fixed for the whole episode."""

from typing import Any

from agent_verify.env.records import World


def get_current_datetime(world: World) -> dict[str, Any]:
    """Get the current local date, time and weekday."""
    return {"datetime": world.now.isoformat(), "weekday": world.now.strftime("%A")}


TOOLS = [get_current_datetime]
