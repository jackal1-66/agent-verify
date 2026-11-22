"""Device settings tools."""

from typing import Annotated, Literal

from pydantic import Field

from agent_verify.env.records import Settings, World
from agent_verify.env.tools import ToolError

SettingName = Literal["airplane_mode", "wifi", "do_not_disturb", "low_power_mode", "ringer_volume"]


def get_settings(world: World) -> Settings:
    """Read all device settings."""
    return world.settings


def set_setting(
    world: World,
    name: SettingName,
    value: Annotated[
        bool | int, Field(description="true/false for switches; 0-100 for ringer_volume.")
    ],
) -> Settings:
    """Change one device setting."""
    # bool is a subclass of int, so the two cases must be told apart explicitly.
    if name == "ringer_volume":
        if isinstance(value, bool) or not 0 <= value <= 100:
            raise ToolError("invalid_arguments", "ringer_volume must be an integer from 0 to 100")
    elif not isinstance(value, bool):
        raise ToolError("invalid_arguments", f"{name} must be true or false")
    world.settings = world.settings.model_copy(update={name: value})
    return world.settings


TOOLS = [get_settings, set_setting]
