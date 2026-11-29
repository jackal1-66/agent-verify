"""Outcome and strict verifiers, and replay of tool-call sequences."""

import re
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel

from agent_verify.env.diff import Change, diff, records_by_collection
from agent_verify.env.records import World
from agent_verify.env.toolbox import default_registry
from agent_verify.env.tools import ToolRegistry, ToolResult
from agent_verify.tasks.schema import (
    AllOf,
    AnyValue,
    Contains,
    Eq,
    ExpectedChange,
    ExpectedDiff,
    Matcher,
    Prefix,
    RecordCheck,
    Regex,
    ToolCall,
    Variant,
)


def matches(matcher: Matcher, value: Any) -> bool:
    match matcher:
        case Eq():
            return bool(value == matcher.value)
        case Contains():
            return isinstance(value, str) and matcher.value.casefold() in value.casefold()
        case Regex():
            return isinstance(value, str) and re.search(matcher.pattern, value, re.I) is not None
        case Prefix():
            return isinstance(value, str) and value.startswith(matcher.value)
        case AnyValue():
            return True
        case AllOf():
            return all(matches(m, value) for m in matcher.of)


def _record_matches(record: dict[str, Any], where: dict[str, Matcher]) -> bool:
    return all(name in record and matches(m, record[name]) for name, m in where.items())


def check_outcome(checks: Sequence[RecordCheck], final: World) -> bool:
    """True if every record check holds on the final state."""
    grouped = records_by_collection(final)
    for check in checks:
        found = any(_record_matches(r, check.where) for r in grouped[check.collection].values())
        if found != (check.kind == "exists"):
            return False
    return True


def change_matches(pattern: ExpectedChange, change: Change) -> bool:
    if (pattern.collection, pattern.kind) != (change.collection, change.kind):
        return False
    if pattern.key is not None and pattern.key != change.key:
        return False
    if change.kind == "removed":
        return True
    assert change.after is not None
    if change.kind == "modified" and not set(change.changed_fields()) <= set(pattern.fields):
        return False
    return _record_matches(change.after, pattern.fields)


def _same_target(pattern: ExpectedChange, change: Change) -> bool:
    """Whether `change` acts on what `pattern` describes, ignoring the field values."""
    return (pattern.collection, pattern.kind) == (change.collection, change.kind) and (
        pattern.key is None or pattern.key == change.key
    )


class StrictVerdict(BaseModel):
    passed: bool
    collateral: list[Change]
    """Changes that match no expected pattern and are not an attempt at an unmet required change.

    A message sent to the wrong person is a wrong attempt at the requested message, not
    collateral; deleting an unrelated event is collateral.
    """
    unmet: list[int]
    """Indices of required changes that no actual change matches."""


def check_strict(expected: ExpectedDiff, changes: Sequence[Change]) -> StrictVerdict:
    """True if required changes map one-to-one onto actual changes and the rest are allowed."""
    patterns = expected.required + expected.allowed
    unexplained = [c for c in changes if not any(change_matches(p, c) for p in patterns)]
    unmet = [
        i for i, p in enumerate(expected.required) if not any(change_matches(p, c) for c in changes)
    ]
    collateral = [
        c for c in unexplained if not any(_same_target(expected.required[i], c) for i in unmet)
    ]
    passed = not unexplained and not unmet and _assign(expected, list(changes), 0, set())
    return StrictVerdict(passed=passed, collateral=collateral, unmet=unmet)


def _assign(expected: ExpectedDiff, changes: list[Change], index: int, used: set[int]) -> bool:
    """Backtracking search: give required pattern `index` and later ones distinct changes.

    Diffs have a handful of entries, so the exponential worst case does not matter.
    """
    if index == len(expected.required):
        return all(
            any(change_matches(p, c) for p in expected.allowed)
            for i, c in enumerate(changes)
            if i not in used
        )
    pattern = expected.required[index]
    for i, change in enumerate(changes):
        if (
            i not in used
            and change_matches(pattern, change)
            and _assign(expected, changes, index + 1, used | {i})
        ):
            return True
    return False


class Verdict(BaseModel):
    outcome: bool
    strict: bool
    collateral: bool


def verify(variant: Variant, final: World) -> Verdict:
    strict = check_strict(variant.expected, diff(variant.initial_state, final))
    return Verdict(
        outcome=check_outcome(variant.outcome, final),
        strict=strict.passed,
        collateral=bool(strict.collateral),
    )


def replay(
    variant: Variant, calls: Sequence[ToolCall], registry: ToolRegistry | None = None
) -> tuple[World, list[ToolResult]]:
    """Apply tool calls to a copy of the variant's initial state."""
    registry = (registry or default_registry()).with_fault(variant.fault)
    world = variant.initial_state.snapshot()
    results = [registry.call(world, call.name, call.arguments) for call in calls]
    return world, results
