from datetime import datetime
from typing import Any

from agent_verify.env.records import World


def test_send_message_records_outgoing_message_at_world_time(world: World, call: Any) -> None:
    result = call("send_message", contact_id="c1", body="Running late")
    assert result.ok
    message = world.messages["m_new1"]
    assert (message.contact_id, message.direction) == ("c1", "outgoing")
    assert message.sent_at == datetime(2026, 12, 31, 10, 0)


def test_send_message_blocked_by_airplane_mode(world: World, call: Any) -> None:
    world.settings.airplane_mode = True
    result = call("send_message", contact_id="c1", body="Hi")
    assert result.error.code == "precondition_failed"
    assert "airplane" in result.error.message
    assert len(world.messages) == 1


def test_send_message_requires_phone_number(call: Any) -> None:
    assert call("send_message", contact_id="c3", body="Hi").error.code == "precondition_failed"


def test_send_message_errors(call: Any) -> None:
    assert call("send_message", contact_id="zz", body="Hi").error.code == "not_found"
    assert call("send_message", contact_id="c1", body="").error.code == "invalid_arguments"


def test_list_messages_newest_first_and_filtered(call: Any) -> None:
    call("send_message", contact_id="c2", body="Confirming")
    assert [m["id"] for m in call("list_messages").output] == ["m_new1", "m1"]
    assert [m["id"] for m in call("list_messages", contact_id="c1").output] == ["m1"]
    assert len(call("list_messages", limit=1).output) == 1


def test_list_messages_errors(call: Any) -> None:
    assert call("list_messages", contact_id="zz").error.code == "not_found"
    assert call("list_messages", limit=0).error.code == "invalid_arguments"
