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

Criterion = Literal["outcome", "robust", "outcome_matched"]


def _accepted(
    tasks: list[Task], episodes: list[ScoredEpisode], criterion: Literal["outcome", "robust"]
) -> dict[str, list[TraceRecord]]:
    if criterion == "outcome":
        accepted = [e for e in episodes if e.outcome]
    else:
        robust = {(r.task_id, r.sample) for r in collect(tasks, episodes) if r.robust}
        accepted = [
            e for e in episodes if e.strict and (e.record.task_id, e.record.sample) in robust
        ]
    by_task: dict[str, list[TraceRecord]] = defaultdict(list)
    for e in sorted(accepted, key=lambda e: e.record.key):
        by_task[e.record.task_id].append(e.record)
    return by_task


def _sample(
    by_task: dict[str, list[TraceRecord]], counts: dict[str, int], rng: random.Random
) -> list[TraceRecord]:
    chosen = []
    for task_id in sorted(counts):
        records = list(by_task[task_id])
        rng.shuffle(records)
        chosen.extend(records[: counts[task_id]])
    return chosen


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
    `outcome_matched`: outcome-accepted trajectories from the tasks `robust` selects, as many
    per task as `robust` selects, which separates the verifier's choice of trajectories from
    the size and task mix of the robust set.
    """
    train_tasks = [t for t in tasks if t.family not in HELDOUT_FAMILIES]
    train_ids = {t.id for t in train_tasks}
    episodes = [e for e in scored if e.record.task_id in train_ids]
    base = "robust" if criterion == "outcome_matched" else criterion
    by_task = _accepted(train_tasks, episodes, base)
    counts = {task_id: min(len(rs), per_task) for task_id, rs in by_task.items()}
    chosen = _sample(by_task, counts, random.Random(seed))
    if criterion != "outcome_matched":
        return chosen
    outcome = _accepted(train_tasks, episodes, "outcome")
    return _sample(outcome, counts, random.Random(f"{seed}:matched"))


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
