"""Execute a run: every (task, variant, sample) episode, resumable and idempotent."""

import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime

import openai

from agent_verify.agent.backend import Backend
from agent_verify.agent.fake import FakeBackend, smoke
from agent_verify.agent.loop import derive_seed, run_episode
from agent_verify.agent.vllm import VLLMBackend
from agent_verify.env.diff import diff
from agent_verify.env.toolbox import default_registry
from agent_verify.log import fields
from agent_verify.run.config import ModelSection, RunConfig
from agent_verify.run.provenance import code_version, task_set_id
from agent_verify.run.traces import TraceKey, TraceRecord, TraceWriter, read_traces
from agent_verify.tasks.schema import Task, Variant
from agent_verify.tasks.store import load_tasks

logger = logging.getLogger(__name__)

TRACES_FILE = "traces.jsonl"
RUN_FILE = "run.json"


@dataclass(frozen=True)
class WorkItem:
    task: Task
    variant: Variant
    sample: int

    @property
    def key(self) -> TraceKey:
        return (self.task.id, self.variant.name, self.sample)


def make_backend(model: ModelSection) -> Backend:
    if model.backend == "fake":
        return FakeBackend(smoke(model.fake_failure_rate))
    base_url, api_key = model.base_url, "unused"
    if model.backend == "api":
        assert model.base_url_env is not None and model.api_key_env is not None
        missing = [v for v in (model.base_url_env, model.api_key_env) if not os.environ.get(v)]
        if missing:
            raise ValueError(f"set the environment variables {missing} for the api backend")
        base_url, api_key = os.environ[model.base_url_env], os.environ[model.api_key_env]
    served = [m.id for m in openai.OpenAI(base_url=base_url, api_key=api_key).models.list()]
    if model.name not in served:
        # The endpoint's address is not logged: for `api` it is kept out of files on purpose.
        raise ValueError(f"the {model.backend} server serves {served}, not {model.name}")
    return VLLMBackend(
        base_url, model.name, model.timeout_s, api_key=api_key, hosted=model.backend == "api"
    )


def plan(config: RunConfig, tasks: list[Task]) -> list[WorkItem]:
    section = config.run
    items: list[WorkItem] = []
    for task in tasks:
        if section.split != "all" and task.split != section.split:
            continue
        if section.families and task.family not in section.families:
            continue
        for variant in task.variants:
            if section.variants and variant.name not in section.variants:
                continue
            items.extend(WorkItem(task, variant, s) for s in range(section.samples))
    return items


def _check_resume(config: RunConfig) -> None:
    """Refuse to append to traces produced under a different configuration."""
    path = config.run.output_dir / RUN_FILE
    fingerprint = config.fingerprint()
    if path.exists():
        previous = json.loads(path.read_text())["fingerprint"]
        if previous != fingerprint:
            raise ValueError(
                f"{config.run.output_dir} holds traces from a different configuration "
                f"({previous} != {fingerprint}); use a new output_dir"
            )
    else:
        payload = {"fingerprint": fingerprint, "config": config.model_dump(mode="json")}
        path.write_text(json.dumps(payload, indent=2) + "\n")


def run(config: RunConfig, backend: Backend, *, limit: int | None = None) -> int:
    """Run every missing episode; returns how many were run in this invocation."""
    out = config.run.output_dir
    out.mkdir(parents=True, exist_ok=True)
    _check_resume(config)
    tasks = load_tasks(config.run.tasks_dir)
    done = {r.key for r in read_traces(out / TRACES_FILE)}
    todo = [item for item in plan(config, tasks) if item.key not in done]
    if limit is not None:
        todo = todo[:limit]
    logger.info("run starting", extra=fields(run=config.run.name, done=len(done), todo=len(todo)))
    writer = TraceWriter(out / TRACES_FILE)
    registry = default_registry()
    provenance = {
        "code_version": code_version(),
        "task_set": task_set_id(config.run.tasks_dir),
    }

    def execute(item: WorkItem) -> TraceRecord:
        seed = derive_seed(config.run.seed, *item.key)
        started = time.monotonic()
        started_at = datetime.now(UTC).isoformat(timespec="seconds")
        episode = run_episode(
            backend,
            registry.with_fault(item.variant.fault),
            item.variant.initial_state,
            item.variant.instruction,
            sampling=config.sampling,
            seed=seed,
            max_steps=config.run.max_steps,
            max_retries=config.run.max_retries,
        )
        return TraceRecord(
            run=config.run.name,
            task_id=item.task.id,
            family=item.task.family,
            split=item.task.split,
            variant=item.variant.name,
            variant_kind=item.variant.kind,
            sample=item.sample,
            seed=seed,
            model=config.model.name,
            revision=config.model.revision,
            backend=config.model.backend,
            sampling=config.sampling,
            messages=episode.messages,
            termination=episode.termination,
            steps=episode.steps,
            retries=episode.retries,
            backend_errors=episode.backend_errors,
            usage=episode.usage,
            changes=diff(item.variant.initial_state, episode.final_state),
            started_at=started_at,
            duration_s=round(time.monotonic() - started, 3),
            **provenance,
        )

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=config.run.workers) as pool:
        futures = [pool.submit(execute, item) for item in todo]
        for count, future in enumerate(as_completed(futures), start=1):
            writer.write(future.result())
            if count % 100 == 0 or count == len(todo):
                logger.info(
                    "progress",
                    extra=fields(
                        done=count, total=len(todo), elapsed_s=round(time.monotonic() - started)
                    ),
                )
    return len(todo)
