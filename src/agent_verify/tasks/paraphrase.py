"""Reworded instructions, written once by a chat model and committed as data.

Templates give every family a handful of phrasings. A paraphrase variant asks for the same
thing in other words, to measure how much success depends on the template's wording. The
paraphrases are produced by `agent-verify tasks paraphrase`, checked to keep every detail the
verifiers look at, and stored in `data/`; generator version 5 reads them, so task sets stay
reproducible without the model.
"""

import json
import re
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from agent_verify.agent.backend import Backend, BackendError, ChatMessage, SamplingParams
from agent_verify.agent.loop import derive_seed
from agent_verify.tasks.schema import Task, Variant

PARAPHRASE_FILE = Path(__file__).parent / "data" / "paraphrases-v1.jsonl"
"""Paraphrases of the originals of `tasks/v1` (generator seed 0, 25 tasks per family)."""

PARAPHRASE_PROMPT = """\
Rewrite the user's request to a phone assistant so that it is worded differently, as another \
person might say it. Keep its meaning exactly: the same action, and every name, title, date, \
time, number, email address and piece of message text unchanged. Do not add details. Reply with \
the rewritten request only, on one line, without quotes."""

GREEDY = SamplingParams(temperature=0.0, top_p=1.0, max_tokens=200)
RETRY = SamplingParams(temperature=0.8, top_p=0.95, max_tokens=200)


class Paraphrase(BaseModel):
    task_id: str
    instruction: str
    """The original instruction it rewrites (a stale paraphrase is detected by comparing)."""
    paraphrase: str
    model: str
    revision: str
    attempt: int
    rejected: str | None = None
    """Set by reading the paraphrase: how it changes what the request asks for. The automatic
    checks keep names, numbers and checked strings, but not who does what to whom."""


def _strings(spec: Any) -> Iterator[str]:
    """String values that the verifiers compare (eq, contains, prefix), at any depth."""
    if isinstance(spec, dict):
        if spec.get("op") in ("eq", "contains", "prefix") and isinstance(spec.get("value"), str):
            yield spec["value"]
        for value in spec.values():
            yield from _strings(value)
    elif isinstance(spec, list):
        for value in spec:
            yield from _strings(value)


def required_phrases(variant: Variant) -> list[str]:
    """Parts of the instruction a paraphrase must keep, compared case-insensitively.

    The strings the verifiers check that the instruction contains (message text, titles,
    addresses), every token with a digit (times, dates, numbers), and capitalised words after
    the first (names, event titles; also a word that opens a later sentence, which is stricter
    than needed).
    """
    instruction = variant.instruction
    specs = [c.model_dump() for c in variant.outcome] + [variant.expected.model_dump()]
    checked = {
        s for spec in specs for s in _strings(spec) if s and s.lower() in instruction.lower()
    }
    words = re.findall(r"[\w@.+'-]+", instruction)
    digits = {w.rstrip(".") for w in words if any(ch.isdigit() for ch in w)}
    names = {w for w in words[1:] if w[0].isupper() and w != "I" and not w.startswith("I'")}
    return sorted(checked | digits | names)


def problem(variant: Variant, text: str) -> str | None:
    """Why `text` is not an acceptable paraphrase of the variant's instruction, or None."""
    if not text or "\n" in text.strip():
        return "not a single line"
    if text.strip().lower() == variant.instruction.lower():
        return "identical to the original"
    missing = [p for p in required_phrases(variant) if p.lower() not in text.lower()]
    if missing:
        return f"drops {missing}"
    return None


def paraphrase_task(
    task: Task, backend: Backend, model: str, revision: str, attempts: int = 4
) -> tuple[Paraphrase | None, list[str]]:
    """The first acceptable paraphrase (greedy first, then sampled), and the rejections."""
    rejected: list[str] = []
    messages = [
        ChatMessage(role="system", content=PARAPHRASE_PROMPT),
        ChatMessage(role="user", content=task.original.instruction),
    ]
    for attempt in range(attempts):
        sampling = GREEDY if attempt == 0 else RETRY
        try:
            completion = backend.complete(messages, [], sampling, derive_seed(task.id, attempt))
        except BackendError as exc:
            rejected.append(f"{exc.kind}: {exc.message[:100]}")
            continue
        text = (completion.content or "").strip().strip('"').strip()
        reason = problem(task.original, text)
        if reason is None:
            return (
                Paraphrase(
                    task_id=task.id,
                    instruction=task.original.instruction,
                    paraphrase=text,
                    model=model,
                    revision=revision,
                    attempt=attempt,
                ),
                rejected,
            )
        rejected.append(f"{reason}: {text!r}")
    return None, rejected


@cache
def load_paraphrases(path: Path = PARAPHRASE_FILE) -> dict[str, Paraphrase]:
    return {
        p.task_id: p
        for p in (Paraphrase.model_validate_json(line) for line in path.read_text().splitlines())
    }


def write_paraphrases(path: Path, paraphrases: list[Paraphrase]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(p.model_dump()) + "\n" for p in paraphrases))
