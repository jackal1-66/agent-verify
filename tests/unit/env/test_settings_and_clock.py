from typing import Any

import pytest

from agent_verify.env.records import World


def test_get_settings(call: Any) -> None:
    assert call("get_settings").output["airplane_mode"] is False


@pytest.mark.parametrize(
    ("name", "value"),
    [("airplane_mode", True), ("wifi", False), ("do_not_disturb", True), ("ringer_volume", 0)],
)
def test_set_setting(world: World, call: Any, name: str, value: bool | int) -> None:
    assert call("set_setting", name=name, value=value).ok
    assert getattr(world.settings, name) == value


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("airplane_mode", 1),
        ("ringer_volume", True),
        ("ringer_volume", 101),
        ("ringer_volume", -1),
        ("bluetooth", True),
    ],
)
def test_set_setting_rejects_bad_values(
    world: World, call: Any, name: str, value: bool | int
) -> None:
    before = world.settings.model_copy()
    assert call("set_setting", name=name, value=value).error.code == "invalid_arguments"
    assert world.settings == before


def test_get_current_datetime(call: Any) -> None:
    assert call("get_current_datetime").output == {
        "datetime": "2026-12-31T10:00:00",
        "weekday": "Thursday",
    }
