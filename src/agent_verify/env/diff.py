"""Record-level differences between two world states."""

from typing import Any, Literal

from pydantic import BaseModel

from agent_verify.env.records import Record, World

SINGLETON_KEY = "-"
"""Key used for records that are a single object rather than a collection (settings)."""


class Change(BaseModel):
    collection: str
    key: str
    kind: Literal["added", "removed", "modified"]
    before: dict[str, Any] | None
    after: dict[str, Any] | None

    def changed_fields(self) -> dict[str, tuple[Any, Any]]:
        """Fields whose value differs, as (before, after). Empty for additions and removals."""
        if self.before is None or self.after is None:
            return {}
        return {
            name: (self.before[name], self.after[name])
            for name in self.before
            if self.before[name] != self.after[name]
        }


def records_by_collection(world: World) -> dict[str, dict[str, dict[str, Any]]]:
    """Every record of the world in JSON form, grouped by collection and keyed by id.

    Fields that are neither a dict of records nor a single record (the clock, the id counter)
    are not user-visible state and are left out.
    """
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for name in type(world).model_fields:
        value = getattr(world, name)
        if isinstance(value, Record):
            grouped[name] = {SINGLETON_KEY: value.model_dump(mode="json")}
        elif isinstance(value, dict):
            grouped[name] = {key: record.model_dump(mode="json") for key, record in value.items()}
    return grouped


def diff(before: World, after: World) -> list[Change]:
    """Changes from `before` to `after`, sorted by collection and key; ordering is ignored."""
    old, new = records_by_collection(before), records_by_collection(after)
    changes: list[Change] = []
    for collection in sorted(old.keys() | new.keys()):
        old_records = old.get(collection, {})
        new_records = new.get(collection, {})
        for key in sorted(old_records.keys() | new_records.keys()):
            prev, curr = old_records.get(key), new_records.get(key)
            if prev == curr:
                continue
            kind: Literal["added", "removed", "modified"]
            if prev is None:
                kind = "added"
            elif curr is None:
                kind = "removed"
            else:
                kind = "modified"
            changes.append(
                Change(collection=collection, key=key, kind=kind, before=prev, after=curr)
            )
    return changes
