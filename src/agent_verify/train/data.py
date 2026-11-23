"""Select verifier-accepted trajectories and convert them to chat-template messages."""

import json
import random
from collections import defaultdict
from typing import Any, Literal

from agent_verify.agent.backend import ChatMessage
from agent_verify.analysis.measure import collect
from agent_verify.analysis.score import ScoredEpisode
from agent_verify.run.traces import TraceRecord
from agent_verify.tasks.families import HELDOUT_FAMILIES
from agent_verify.tasks.schema import Task

Criterion = Literal["outcome", "robust"]


def select(
    tasks: list[Task],
    scored: list[ScoredEpisode],
    criterion: Criterion,
    *,
    per_task: int,
    seed: int,
) -> list[TraceRecord]:
    """Trajectories accepted under `criterion`, at most `per_task` per task, never held-out.

    `outcome`: every trajectory the outcome verifier accepts on its own variant.
    `robust`: every trajectory that passes the strict verifier and belongs to a sample whose
    original and perturbation variants all pass, i.e. what strict and robust checks accept.
    """
    train_tasks = [t for t in tasks if t.family not in HELDOUT_FAMILIES]
    train_ids = {t.id for t in train_tasks}
    episodes = [e for e in scored if e.record.task_id in train_ids]
    if criterion == "outcome":
        accepted = [e for e in episodes if e.outcome]
    else:
        robust = {(r.task_id, r.sample) for r in collect(train_tasks, episodes) if r.robust}
        accepted = [
            e for e in episodes if e.strict and (e.record.task_id, e.record.sample) in robust
        ]
    by_task: dict[str, list[TraceRecord]] = defaultdict(list)
    for e in sorted(accepted, key=lambda e: e.record.key):
        by_task[e.record.task_id].append(e.record)
    rng = random.Random(seed)
    chosen = []
    for task_id in sorted(by_task):
        records = by_task[task_id]
        rng.shuffle(records)
        chosen.extend(records[:per_task])
    return chosen


def to_template_messages(messages: list[ChatMessage]) -> list[dict[str, Any]]:
    """Messages as Hugging Face chat templates expect them (arguments as JSON objects)."""
    converted: list[dict[str, Any]] = []
    for m in messages:
        item: dict[str, Any] = {"role": m.role, "content": m.content or ""}
        if m.tool_calls:
            item["tool_calls"] = [
                {
                    "type": "function",
                    "id": c.id,
                    "function": {"name": c.name, "arguments": json.loads(c.arguments)},
                }
                for c in m.tool_calls
            ]
        if m.tool_call_id is not None:
            item["tool_call_id"] = m.tool_call_id
        converted.append(item)
    return converted
