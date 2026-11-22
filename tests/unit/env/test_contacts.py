from typing import Any

from agent_verify.env.records import World


def test_search_matches_name_relationship_and_email_case_insensitively(call: Any) -> None:
    assert [c["id"] for c in call("search_contacts", query="ana").output] == ["c1", "c2"]
    assert [c["id"] for c in call("search_contacts", query="DENTIST").output] == ["c2"]
    assert [c["id"] for c in call("search_contacts", query="ben@").output] == ["c3"]


def test_search_returns_contacts_in_stored_order(world: World, call: Any) -> None:
    world.contacts = {"c2": world.contacts["c2"], "c1": world.contacts["c1"]}
    assert [c["id"] for c in call("search_contacts", query="ana").output] == ["c2", "c1"]


def test_search_without_match_is_empty_not_an_error(call: Any) -> None:
    result = call("search_contacts", query="zelda")
    assert result.ok and result.output == []


def test_search_rejects_empty_query(call: Any) -> None:
    assert call("search_contacts", query="").error.code == "invalid_arguments"


def test_get_contact(call: Any) -> None:
    assert call("get_contact", contact_id="c3").output["name"] == "Ben Okafor"
    assert call("get_contact", contact_id="nope").error.code == "not_found"


def test_create_contact_issues_deterministic_id(world: World, call: Any) -> None:
    result = call("create_contact", name="Chen Wei", phone="+1 555 0199")
    assert result.output["id"] == "c_new1"
    assert world.contacts["c_new1"].phone == "+1 555 0199"


def test_update_contact_changes_only_given_fields(world: World, call: Any) -> None:
    result = call("update_contact", contact_id="c3", phone="+1 555 0103")
    assert result.ok
    assert world.contacts["c3"].phone == "+1 555 0103"
    assert world.contacts["c3"].email == "ben@example.com"


def test_update_contact_errors(call: Any) -> None:
    assert call("update_contact", contact_id="c3").error.code == "invalid_arguments"
    assert call("update_contact", contact_id="zz", phone="1").error.code == "not_found"


def test_delete_contact(world: World, call: Any) -> None:
    assert call("delete_contact", contact_id="c1").output["id"] == "c1"
    assert "c1" not in world.contacts
    assert call("delete_contact", contact_id="c1").error.code == "not_found"
