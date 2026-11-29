"""Trace records: one JSON line per episode."""

import logging
import threading
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, ValidationError

from agent_verify.agent.backend import ChatMessage, SamplingParams, Usage
from agent_verify.agent.loop import Termination
from agent_verify.env.diff import Change
from agent_verify.log import fields
from agent_verify.tasks.schema import VariantKind

logger = logging.getLogger(__name__)

TRACE_SCHEMA_VERSION: Final = 1

TraceKey = tuple[str, str, int]


class TraceRecord(BaseModel):
    schema_version: Literal[1] = TRACE_SCHEMA_VERSION
    run: str
    task_id: str
    family: str
    split: str
    variant: str
    variant_kind: VariantKind
    sample: int
    seed: int
    model: str
    revision: str
    backend: str
    sampling: SamplingParams
    code_version: str
    task_set: str
    messages: list[ChatMessage]
    termination: Termination
    steps: int
    retries: int
    backend_errors: list[str]
    usage: Usage
    changes: list[Change]
    started_at: str
    duration_s: float

    @property
    def key(self) -> TraceKey:
        return (self.task_id, self.variant, self.sample)


class TraceWriter:
    """Appends records (traces, or any model such as judgments) to a JSONL file; safe to call
    from several threads."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    def write(self, record: BaseModel) -> None:
        line = record.model_dump_json() + "\n"
        with self._lock, self._path.open("a") as handle:
            handle.write(line)
            handle.flush()


def read_traces(path: Path) -> list[TraceRecord]:
    """Read every record. A truncated last line (a crash mid-write) is skipped with a warning."""
    if not path.exists():
        return []
    lines = path.read_text().splitlines()
    records = []
    for number, line in enumerate(lines, start=1):
        try:
            records.append(TraceRecord.model_validate_json(line))
        except ValidationError:
            if number == len(lines):
                logger.warning("skipping truncated last line", extra=fields(path=str(path)))
                continue
            raise
    return records
