"""Builders for trace records and scored episodes from hand-written tool calls."""

import json
from typing import Any

from agent_verify.agent.backend import ChatMessage, SamplingParams, ToolCallRequest, Usage
from agent_verify.analysis.score import ScoredEpisode, score
from agent_verify.env.diff import diff
from agent_verify.env.toolbox import default_registry
from agent_verify.run.traces import TraceRecord
from agent_verify.tasks.schema import Task, ToolCall, Variant
from agent_verify.tasks.verifiers import replay

REGISTRY = default_registry()


def record(
    task: Task,
    variant: Variant,
    calls: list[ToolCall],
    *,
    sample: int = 0,
    termination: Any = "final_answer",
) -> TraceRecord:
    final, _ = replay(variant, calls)
    messages = [ChatMessage(role="user", content=variant.instruction)]
    for i, c in enumerate(calls):
        request = ToolCallRequest(id=f"c{i}", name=c.name, arguments=json.dumps(c.arguments))
        messages.append(ChatMessage(role="assistant", tool_calls=[request]))
    messages.append(ChatMessage(role="assistant", content="done"))
    return TraceRecord(
        run="t",
        task_id=task.id,
        family=task.family,
        split=task.split,
        variant=variant.name,
        variant_kind=variant.kind,
        sample=sample,
        seed=0,
        model="m",
        revision="r",
        backend="fake",
        sampling=SamplingParams(),
        code_version="x",
        task_set="y",
        messages=messages,
        termination=termination,
        steps=len(calls) + 1,
        retries=0,
        backend_errors=[],
        usage=Usage(),
        changes=diff(variant.initial_state, final),
        started_at="2026-01-01T00:00:00+00:00",
        duration_s=0.0,
    )


def scored(task: Task, variant: Variant, calls: list[ToolCall], **kw: Any) -> ScoredEpisode:
    return score(record(task, variant, calls, **kw), variant, REGISTRY)


def episodes_for(task: Task, sample: int, plans: dict[str, list[ToolCall]]) -> list[ScoredEpisode]:
    """One episode per variant; variants not in `plans` follow their reference."""
    return [scored(task, v, plans.get(v.name, v.reference), sample=sample) for v in task.variants]
