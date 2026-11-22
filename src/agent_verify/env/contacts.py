"""Contact book tools."""

from typing import Annotated

from pydantic import Field

from agent_verify.env.records import Contact, World
from agent_verify.env.tools import ToolError, lookup

ContactId = Annotated[str, Field(description="Contact id, as returned by search_contacts.")]


def search_contacts(
    world: World,
    query: Annotated[
        str, Field(min_length=1, description="Text to match against name, relationship or email.")
    ],
) -> list[Contact]:
    """Find contacts whose name, relationship or email contains the query (case-insensitive)."""
    needle = query.casefold()
    return [
        contact
        for contact in world.contacts.values()
        if any(
            needle in field.casefold()
            for field in (contact.name, contact.relationship, contact.email)
            if field is not None
        )
    ]


def get_contact(world: World, contact_id: ContactId) -> Contact:
    """Get one contact by id."""
    return lookup(world.contacts, contact_id, "contact")


def create_contact(
    world: World,
    name: Annotated[str, Field(min_length=1)],
    phone: str | None = None,
    email: str | None = None,
    relationship: Annotated[
        str | None, Field(description="How the user knows them, e.g. 'sister' or 'dentist'.")
    ] = None,
) -> Contact:
    """Add a new contact."""
    contact = Contact(
        id=world.new_id("c"), name=name, phone=phone, email=email, relationship=relationship
    )
    world.contacts[contact.id] = contact
    return contact


def update_contact(
    world: World,
    contact_id: ContactId,
    name: Annotated[str | None, Field(min_length=1)] = None,
    phone: str | None = None,
    email: str | None = None,
    relationship: str | None = None,
) -> Contact:
    """Change fields of a contact. Fields left out are not changed."""
    contact = lookup(world.contacts, contact_id, "contact")
    updates = {
        key: value
        for key, value in {
            "name": name,
            "phone": phone,
            "email": email,
            "relationship": relationship,
        }.items()
        if value is not None
    }
    if not updates:
        raise ToolError("invalid_arguments", "no fields to update")
    updated = contact.model_copy(update=updates)
    world.contacts[contact_id] = updated
    return updated


def delete_contact(world: World, contact_id: ContactId) -> Contact:
    """Delete a contact. Returns the deleted contact."""
    lookup(world.contacts, contact_id, "contact")
    return world.contacts.pop(contact_id)


TOOLS = [search_contacts, get_contact, create_contact, update_contact, delete_contact]
