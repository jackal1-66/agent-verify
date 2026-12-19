"""`agent-verify judge`: grade every trajectory of some runs with a chat model (resumable)."""

import json
import logging
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from agent_verify.agent.backend import Backend, BackendError, SamplingParams, Usage
from agent_verify.agent.loop import derive_seed
from agent_verify.agent.vllm import VLLMBackend
from agent_verify.env.records import World
from agent_verify.judge.prompt import JudgeView, judge_messages, parse_verdict, prompt_version
from agent_verify.log import fields
from agent_verify.run.config import ModelSection, Strict, drop_access_fields
from agent_verify.run.provenance import task_set_id
from agent_verify.run.runner import RUN_FILE, TRACES_FILE, make_backend
from agent_verify.run.traces import TraceRecord, TraceWriter, read_traces
from agent_verify.tasks.store import load_tasks

logger = logging.getLogger(__name__)

JUDGMENTS_FILE = "judgments.jsonl"
JUDGE_FILE = "judge.json"

JudgmentKey = tuple[str, str, str, int]
"""Judged run name, task id, variant, sample."""


class JudgeSection(Strict):
    name: str
    output_dir: Path
    runs: list[Path] = Field(min_length=1)
    """Run output directories whose trajectories are judged."""
    view: JudgeView = "transcript"
    """`state` also shows the judge the phone's data before the request and the changes made."""
    seed: int = 0
    max_retries: int = Field(default=2, ge=0)
    workers: int = Field(default=32, ge=1)


class JudgeConfig(Strict):
    judge: JudgeSection
    model: ModelSection
    sampling: SamplingParams = Field(
        default_factory=lambda: SamplingParams(temperature=0.0, top_p=1.0, max_tokens=768)
    )


def load_judge_config(path: Path) -> JudgeConfig:
    with path.open("rb") as handle:
        return JudgeConfig.model_validate(tomllib.load(handle))


class Judgment(BaseModel):
    schema_version: Literal[1] = 1
    judged_run: str
    task_id: str
    variant: str
    sample: int
    verdict: bool | None
    """True for PASS, False for FAIL, None if no attempt produced a verdict line."""
    text: str | None
    judge: str
    revision: str
    prompt_version: str
    seed: int
    attempts: int
    errors: list[str]
    usage: Usage

    @property
    def key(self) -> JudgmentKey:
        return (self.judged_run, self.task_id, self.variant, self.sample)


def read_judgments(path: Path) -> list[Judgment]:
    if not path.exists():
        return []
    return [Judgment.model_validate_json(line) for line in path.read_text().splitlines() if line]


def judge_record(
    record: TraceRecord, backend: Backend, config: JudgeConfig, initial_state: World | None = None
) -> Judgment:
    """Ask for a verdict; a call that fails or gives no verdict line is retried with a new seed.

    The state view needs the variant's `initial_state`; the transcript view must not get one.
    """
    if (config.judge.view == "state") != (initial_state is not None):
        raise ValueError(f"the {config.judge.view} view needs initial_state only with 'state'")
    messages = judge_messages(record, initial_state)
    errors: list[str] = []
    text: str | None = None
    verdict: bool | None = None
    usage = Usage()
    base_seed = derive_seed(config.judge.seed, record.run, *record.key)
    attempts = 0
    for attempt in range(config.judge.max_retries + 1):
        attempts = attempt + 1
        try:
            completion = backend.complete(
                messages, [], config.sampling, derive_seed(base_seed, attempt)
            )
        except BackendError as exc:
            errors.append(f"{exc.kind}: {exc.message[:200]}")
            continue
        text = completion.content
        usage = Usage(
            prompt_tokens=usage.prompt_tokens + completion.usage.prompt_tokens,
            completion_tokens=usage.completion_tokens + completion.usage.completion_tokens,
        )
        verdict = parse_verdict(text)
        if verdict is not None:
            break
        errors.append("no verdict line")
    return Judgment(
        judged_run=record.run,
        task_id=record.task_id,
        variant=record.variant,
        sample=record.sample,
        verdict=verdict,
        text=text,
        judge=config.model.name,
        revision=config.model.revision,
        prompt_version=prompt_version(config.judge.view),
        seed=base_seed,
        attempts=attempts,
        errors=errors,
        usage=usage,
    )


def _fingerprint(config: JudgeConfig) -> dict[str, object]:
    """Every setting that affects verdicts. The judged runs are not part of it: more runs can be
    judged into the same directory later."""
    data = config.model_dump(mode="json")
    del data["judge"]["workers"], data["judge"]["runs"]
    drop_access_fields(data["model"])
    if data["judge"]["view"] == "transcript":
        del data["judge"]["view"]  # judgments made before views existed stay resumable
    data["prompt_version"] = prompt_version(config.judge.view)
    return data


def _check_resume(config: JudgeConfig) -> None:
    path = config.judge.output_dir / JUDGE_FILE
    current = _fingerprint(config)
    if path.exists() and json.loads(path.read_text()) != current:
        raise ValueError(
            f"{config.judge.output_dir} holds judgments from a different judge setup or prompt; "
            "use a new output_dir"
        )
    path.write_text(json.dumps(current, indent=2) + "\n")


def initial_states(run_dir: Path, records: list[TraceRecord]) -> list[World]:
    """Each record's starting phone data, from the task set the run used (checked by hash)."""
    tasks_dir = Path(json.loads((run_dir / RUN_FILE).read_text())["config"]["run"]["tasks_dir"])
    by_id = {t.id: t for t in load_tasks(tasks_dir)}
    expected = task_set_id(tasks_dir)
    states = []
    for r in records:
        if r.task_set != expected:
            raise ValueError(f"{run_dir}: {r.key} comes from another task set than {tasks_dir}")
        states.append(by_id[r.task_id].variant(r.variant).initial_state)
    return states


def make_judge_backend(config: JudgeConfig) -> Backend:
    backend = make_backend(config.model)
    if not isinstance(backend, VLLMBackend):
        raise ValueError("the judge needs a vllm model backend")
    return backend


def run_judge(config: JudgeConfig, backend: Backend, *, limit: int | None = None) -> int:
    """Judge every trajectory not judged yet; returns how many were judged in this call."""
    out = config.judge.output_dir
    out.mkdir(parents=True, exist_ok=True)
    _check_resume(config)
    done = {j.key for j in read_judgments(out / JUDGMENTS_FILE)}
    todo: list[tuple[TraceRecord, World | None]] = []
    for run_dir in config.judge.runs:
        records = [r for r in read_traces(run_dir / TRACES_FILE) if (r.run, *r.key) not in done]
        states = initial_states(run_dir, records) if config.judge.view == "state" else None
        todo += [(r, states[i] if states else None) for i, r in enumerate(records)]
    if limit is not None:
        todo = todo[:limit]
    logger.info("judging", extra=fields(judge=config.judge.name, done=len(done), todo=len(todo)))
    writer = TraceWriter(out / JUDGMENTS_FILE)
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=config.judge.workers) as pool:
        futures = [pool.submit(judge_record, r, backend, config, s) for r, s in todo]
        for count, future in enumerate(as_completed(futures), start=1):
            writer.write(future.result())
            if count % 500 == 0 or count == len(todo):
                logger.info(
                    "progress",
                    extra=fields(
                        done=count, total=len(todo), elapsed_s=round(time.monotonic() - started)
                    ),
                )
    return len(todo)
