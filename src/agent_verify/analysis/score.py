"""Re-derive verdicts from traces by replaying the recorded tool calls."""

from pydantic import BaseModel

from agent_verify.env.diff import diff
from agent_verify.env.records import World
from agent_verify.env.toolbox import default_registry
from agent_verify.env.tools import ToolRegistry, ToolResult
from agent_verify.run.traces import TraceRecord
from agent_verify.tasks.schema import Task, Variant
from agent_verify.tasks.verifiers import check_outcome, check_strict


class ScoredEpisode(BaseModel):
    record: TraceRecord
    outcome: bool
    strict: bool
    collateral: bool
    results: list[ToolResult]
    """Result of every tool call, in order."""


def replay_trace(
    record: TraceRecord, variant: Variant, registry: ToolRegistry
) -> tuple[World, list[ToolResult]]:
    world = variant.initial_state.snapshot()
    registry = registry.with_fault(variant.fault)
    results = [
        registry.call(world, call.name, call.arguments)
        for message in record.messages
        if message.role == "assistant"
        for call in message.tool_calls
    ]
    return world, results


def score(record: TraceRecord, variant: Variant, registry: ToolRegistry) -> ScoredEpisode:
    final, results = replay_trace(record, variant, registry)
    changes = diff(variant.initial_state, final)
    if changes != record.changes:
        raise ValueError(f"replaying {record.key} does not reproduce the recorded state changes")
    strict = check_strict(variant.expected, changes)
    return ScoredEpisode(
        record=record,
        outcome=check_outcome(variant.outcome, final),
        strict=strict.passed,
        collateral=bool(strict.collateral),
        results=results,
    )


def score_all(records: list[TraceRecord], tasks: list[Task]) -> list[ScoredEpisode]:
    by_id = {t.id: t for t in tasks}
    registry = default_registry()
    return [score(r, by_id[r.task_id].variant(r.variant), registry) for r in records]
