"""Online reinforcement learning with group-relative advantages (GRPO-style), LoRA, one GPU.

Each iteration:

1. draws prompts (variants of training-family tasks: originals, perturbations and contrasts);
2. runs `group_size` episodes of each in the simulated phone, sampling from the current policy
   served by vLLM;
3. rewards each trajectory with one verifier on its own variant (`outcome` or `strict`), or with
   an LLM judge's verdict on its transcript (`judge`);
4. takes one policy-gradient step on the assistant tokens, weighting each trajectory by its
   advantage, its reward minus the mean reward of its group. A group whose rewards are all equal
   has zero advantage and contributes nothing, which is why the report's "mixed groups" column
   predicts how much signal a verifier gives.

Updates are on-policy (one step per batch of fresh rollouts), so the importance ratio is 1 and
needs no clipping; there is no KL penalty. Advantages are not divided by the group's standard
deviation, and the loss is averaged over all trained tokens of the step.

The trainer owns the vLLM server. With `serving = "lora"` the server loads each new adapter at
run time; with `"merged"` (for GPUs where vLLM's LoRA kernels do not run) the adapter is merged
into the base weights and the server restarted. Every iteration is checkpointed, and a stopped
run resumes from the last one.

With the judge reward (merged serving only), each iteration stops the policy server, moves the
trainer's weights to the CPU, serves the judge on the GPU to grade the iteration's rollouts with
the same prompt and sampling as `agent-verify judge`, then stops it and trains. The verdicts are
recorded next to the rollouts; a trajectory the judge gives no verdict for gets reward 0.
"""

import json
import logging
import os
import random
import signal
import subprocess
import time
import tomllib
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import httpx
import torch
from peft import LoraConfig, PeftModel, get_peft_model
from pydantic import BaseModel, ConfigDict, Field, model_validator
from torch.amp.grad_scaler import GradScaler
from transformers import AutoModelForCausalLM

from agent_verify.agent.backend import SamplingParams
from agent_verify.agent.loop import derive_seed, run_episode
from agent_verify.agent.vllm import VLLMBackend
from agent_verify.analysis.rewards import CONFIG_FILE, ROLLOUTS_FILE
from agent_verify.analysis.score import score
from agent_verify.env.diff import diff
from agent_verify.env.toolbox import default_registry
from agent_verify.judge.runner import (
    JUDGMENTS_FILE,
    JudgeConfig,
    Judgment,
    judge_record,
    load_judge_config,
)
from agent_verify.log import fields
from agent_verify.run.provenance import code_version, task_set_id
from agent_verify.run.traces import TraceRecord, TraceWriter, read_traces
from agent_verify.tasks.families import HELDOUT_FAMILIES
from agent_verify.tasks.schema import Task, Variant
from agent_verify.tasks.store import load_tasks
from agent_verify.train.sft import (
    IGNORE,
    LORA_TARGETS,
    Tokenized,
    collate,
    load_tokenizer,
    merge,
    micro_batches,
    tokenize,
)

logger = logging.getLogger(__name__)

LOG_FILE = "grpo_log.jsonl"
STATE_FILE = "state.json"


class GRPOConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    tasks_dir: Path
    split: Literal["dev", "main", "all"] = "main"
    reward: Literal["outcome", "strict", "judge"]
    output_dir: Path
    base_model: str
    revision: str
    iterations: int = Field(default=60, ge=1)
    prompts_per_iteration: int = Field(default=16, ge=1)
    group_size: int = Field(default=8, ge=2)
    max_steps: int = 12
    max_retries: int = 2
    rollout_workers: int = 32
    rollout_sampling: SamplingParams = Field(
        default_factory=lambda: SamplingParams(temperature=1.0, top_p=1.0, max_tokens=1024)
    )
    lora_rank: int = 16
    lora_alpha: int = 32
    learning_rate: float = 5e-5
    max_grad_norm: float = 1.0
    tokens_per_micro_batch: int = 6144
    max_length: int = 8192
    seed: int = 0
    serving: Literal["lora", "merged"] = "lora"
    serve_script: Path = Path("scripts/serve_vllm.sh")
    tool_parser: str = "hermes"
    server_args: list[str] = Field(
        default_factory=lambda: ["--gpu-memory-utilization", "0.45", "--max-model-len", "12288"]
    )
    """Extra `vllm serve` arguments; the server shares the GPU with the trainer."""
    port: int = 8000
    judge_config: Path | None = None
    """An `agent-verify judge` config: its model, sampling, seed and retries grade the rollouts
    when `reward = "judge"` (its runs and output directory are not used)."""
    judge_server_args: list[str] = Field(
        default_factory=lambda: ["--gpu-memory-utilization", "0.85", "--max-model-len", "16384"]
    )
    """Extra `vllm serve` arguments for the judge, which has the GPU to itself."""

    @model_validator(mode="after")
    def _judge_needs_merged_serving(self) -> "GRPOConfig":
        if (self.reward == "judge") != (self.judge_config is not None):
            raise ValueError("judge_config is required with reward = 'judge' and only then")
        if self.reward == "judge" and self.serving != "merged":
            raise ValueError("the judge reward needs serving = 'merged' (the GPU is swapped)")
        return self


def load_grpo_config(path: Path) -> GRPOConfig:
    with path.open("rb") as handle:
        return GRPOConfig.model_validate(tomllib.load(handle))


def prompt_pool(tasks: Sequence[Task], split: str) -> list[tuple[Task, Variant]]:
    """Every variant of every training-family task in the split, in a fixed order.

    The repeat control duplicates the original, so it is left out.
    """
    return [
        (task, variant)
        for task in tasks
        if task.family not in HELDOUT_FAMILIES and (split == "all" or task.split == split)
        for variant in task.variants
        if variant.kind != "control"
    ]


def prompts_for(
    pool: Sequence[tuple[Task, Variant]], iteration: int, per_iteration: int, seed: int
) -> list[tuple[Task, Variant]]:
    """The iteration's prompts: consecutive slices of a seeded shuffle, reshuffled every pass."""
    chosen = []
    for k in range(iteration * per_iteration, (iteration + 1) * per_iteration):
        epoch, index = divmod(k, len(pool))
        order = list(range(len(pool)))
        random.Random(f"{seed}:{epoch}").shuffle(order)
        chosen.append(pool[order[index]])
    return chosen


def judge_rewards(
    groups: Sequence[Sequence[TraceRecord]], judgments: dict[tuple[str, str, int], Judgment]
) -> list[list[float]]:
    """1 for a PASS verdict, 0 for FAIL or no verdict, per trajectory of each group."""
    return [
        [float(bool(judgments[(r.task_id, r.variant, r.sample)].verdict)) for r in group]
        for group in groups
    ]


def group_advantages(rewards: Sequence[Sequence[float]]) -> list[list[float]]:
    """Reward minus the group mean, for each trajectory of each group."""
    return [[r - sum(group) / len(group) for r in group] for group in rewards]


class Server:
    """A vLLM server subprocess serving the policy."""

    def __init__(self, config: GRPOConfig, log_path: Path) -> None:
        self.config = config
        self.log_path = log_path
        self.process: subprocess.Popen[bytes] | None = None
        self.base_url = f"http://localhost:{config.port}/v1"

    def start(
        self,
        model: str,
        revision: str,
        served_name: str,
        server_args: Sequence[str] | None = None,
    ) -> None:
        args = [str(self.config.serve_script), model, revision, self.config.tool_parser]
        extra = self.config.server_args if server_args is None else server_args
        args += [*extra, "--port", str(self.config.port)]
        if self.config.serving == "lora":
            args += ["--enable-lora", "--max-lora-rank", str(self.config.lora_rank)]
        env = os.environ | {"SERVED_MODEL_NAME": served_name}
        if self.config.serving == "lora":
            env["VLLM_ALLOW_RUNTIME_LORA_UPDATING"] = "True"
        with self.log_path.open("ab") as log:
            self.process = subprocess.Popen(
                args, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True
            )
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(
                    f"vLLM exited with {self.process.returncode}; see {self.log_path}"
                )
            try:
                if httpx.get(f"{self.base_url}/models", timeout=5).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(5)
        raise RuntimeError(f"vLLM did not start; see {self.log_path}")

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGTERM)
            self.process.wait(timeout=120)
        self.process = None

    def load_adapter(self, name: str, path: Path, previous: str | None) -> None:
        response = httpx.post(
            f"{self.base_url}/load_lora_adapter",
            json={"lora_name": name, "lora_path": str(path.resolve())},
            timeout=300,
        )
        response.raise_for_status()
        if previous is not None:
            httpx.post(
                f"{self.base_url}/unload_lora_adapter", json={"lora_name": previous}, timeout=60
            ).raise_for_status()


def rollouts(
    config: GRPOConfig,
    backend: VLLMBackend,
    served_name: str,
    prompts: Sequence[tuple[Task, Variant]],
    iteration: int,
) -> list[list[TraceRecord]]:
    """`group_size` episodes of each prompt, as trace records (sample = iteration * size + i)."""
    registry = default_registry()
    provenance = {"code_version": code_version(), "task_set": task_set_id(config.tasks_dir)}

    def episode(task: Task, variant: Variant, i: int) -> TraceRecord:
        sample = iteration * config.group_size + i
        seed = derive_seed(config.seed, "grpo", task.id, variant.name, sample)
        started_at = datetime.now(UTC).isoformat(timespec="seconds")
        t0 = time.monotonic()
        result = run_episode(
            backend,
            registry.with_fault(variant.fault),
            variant.initial_state,
            variant.instruction,
            sampling=config.rollout_sampling,
            seed=seed,
            max_steps=config.max_steps,
            max_retries=config.max_retries,
        )
        return TraceRecord(
            run=config.name,
            task_id=task.id,
            family=task.family,
            split=task.split,
            variant=variant.name,
            variant_kind=variant.kind,
            sample=sample,
            seed=seed,
            model=served_name,
            revision=f"iteration-{iteration}",
            backend="vllm",
            sampling=config.rollout_sampling,
            messages=result.messages,
            termination=result.termination,
            steps=result.steps,
            retries=result.retries,
            backend_errors=result.backend_errors,
            usage=result.usage,
            changes=diff(variant.initial_state, result.final_state),
            started_at=started_at,
            duration_s=round(time.monotonic() - t0, 3),
            **provenance,
        )

    with ThreadPoolExecutor(max_workers=config.rollout_workers) as pool:
        futures = [
            [pool.submit(episode, task, variant, i) for i in range(config.group_size)]
            for task, variant in prompts
        ]
        return [[f.result() for f in group] for group in futures]


def judge_rollouts(
    config: GRPOConfig,
    judge: JudgeConfig,
    server: Server,
    groups: Sequence[Sequence[TraceRecord]],
    by_id: dict[str, Task],
) -> dict[tuple[str, str, int], Judgment]:
    """Serve the judge (the policy server must be stopped), grade every rollout, stop it."""
    server.start(judge.model.name, judge.model.revision, judge.model.name, config.judge_server_args)
    try:
        backend = VLLMBackend(server.base_url, judge.model.name, timeout_s=judge.model.timeout_s)
        records = [r for group in groups for r in group]
        states = [
            by_id[r.task_id].variant(r.variant).initial_state
            if judge.judge.view == "state"
            else None
            for r in records
        ]
        with ThreadPoolExecutor(max_workers=judge.judge.workers) as pool:
            judged = list(
                pool.map(lambda r, s: judge_record(r, backend, judge, s), records, states)
            )
    finally:
        server.stop()
    return {(j.task_id, j.variant, j.sample): j for j in judged}


def _policy_loss(
    model: PeftModel, batch: dict[str, torch.Tensor], weights: torch.Tensor, n_tokens: int
) -> torch.Tensor:
    """-sum(advantage * log p(token)) / n_tokens over the labelled (assistant) tokens.

    The output projection is applied only at labelled positions: the full vocabulary logits of
    every position would not fit next to the vLLM server.
    """
    inner = model.get_base_model()
    hidden = inner.model(
        input_ids=batch["input_ids"], attention_mask=batch["attention_mask"]
    ).last_hidden_state
    targets = batch["input_ids"][:, 1:]
    mask = batch["labels"][:, 1:] != IGNORE
    logits = inner.lm_head(hidden[:, :-1][mask]).float()
    logp = torch.log_softmax(logits, dim=-1).gather(-1, targets[mask].unsqueeze(-1)).squeeze(-1)
    token_weights = weights[:, None].expand_as(mask)[mask]
    return -(token_weights * logp).sum() / n_tokens


def train_grpo(config: GRPOConfig) -> Path:
    """Run (or resume) training; returns the merged final model's directory."""
    out = config.output_dir
    out.mkdir(parents=True, exist_ok=True)
    (out / CONFIG_FILE).write_text(config.model_dump_json(indent=2) + "\n")
    state = json.loads((out / STATE_FILE).read_text()) if (out / STATE_FILE).exists() else {}
    start = int(state.get("iteration", 0))
    torch.manual_seed(config.seed)

    tasks = load_tasks(config.tasks_dir)
    by_id = {t.id: t for t in tasks}
    pool = prompt_pool(tasks, config.split)
    tokenizer = load_tokenizer(config.base_model, config.revision)
    tools = default_registry().schemas()
    registry = default_registry()
    judge = load_judge_config(config.judge_config) if config.judge_config else None

    server = Server(config, out / "vllm.log")
    adapters = out / "adapters"
    current = adapters / f"iteration-{start}"
    if config.serving == "lora":
        # Start the server before the trainer takes its share of the GPU.
        server.start(config.base_model, config.revision, config.base_model)

    model = AutoModelForCausalLM.from_pretrained(
        config.base_model,
        revision=config.revision,
        torch_dtype=torch.float16,
        attn_implementation="sdpa",
    ).to("cuda")
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.config.use_cache = False
    if start == 0:
        lora = LoraConfig(
            r=config.lora_rank,
            lora_alpha=config.lora_alpha,
            lora_dropout=0.0,
            target_modules=LORA_TARGETS,
            task_type="CAUSAL_LM",
        )
        peft_model = get_peft_model(model, lora)
        peft_model.save_pretrained(current)
    else:
        peft_model = PeftModel.from_pretrained(model, str(current), is_trainable=True)
    trainable = [p for p in peft_model.parameters() if p.requires_grad]
    for p in trainable:
        p.data = p.data.float()
    optimizer = torch.optim.AdamW(trainable, lr=config.learning_rate, weight_decay=0.0)
    if start > 0:
        optimizer.load_state_dict(torch.load(out / "optimizer.pt", weights_only=True))
    scaler = GradScaler("cuda")

    served = _publish(config, server, current, start, previous=None)
    writer = TraceWriter(out / ROLLOUTS_FILE)
    judgment_writer = TraceWriter(out / JUDGMENTS_FILE)
    for iteration in range(start, config.iterations):
        t0 = time.monotonic()
        backend = VLLMBackend(server.base_url, served, timeout_s=300)
        prompts = prompts_for(pool, iteration, config.prompts_per_iteration, config.seed)
        groups = rollouts(config, backend, served, prompts, iteration)
        rollout_s = time.monotonic() - t0
        scored = [
            [score(r, by_id[r.task_id].variant(r.variant), registry) for r in group]
            for group in groups
        ]
        judgments: dict[tuple[str, str, int], Judgment] = {}
        judge_s = 0.0
        if judge is not None:
            t_judge = time.monotonic()
            server.stop()
            peft_model.to("cpu")
            torch.cuda.empty_cache()
            judgments = judge_rollouts(config, judge, server, groups, by_id)
            peft_model.to("cuda")
            judge_s = time.monotonic() - t_judge
            rewards = judge_rewards(groups, judgments)
        else:
            rewards = [[float(getattr(e, config.reward)) for e in group] for group in scored]
        advantages = group_advantages(rewards)
        items: list[tuple[Tokenized, float]] = []
        dropped = 0
        for group, group_adv in zip(groups, advantages, strict=True):
            for record, advantage in zip(group, group_adv, strict=True):
                if advantage == 0:
                    continue
                tokens = tokenize(record, tokenizer, tools)
                if len(tokens.input_ids) > config.max_length:
                    dropped += 1
                    continue
                items.append((tokens, advantage))

        t1 = time.monotonic()
        peft_model.train()
        weight_of = {id(t): a for t, a in items}
        n_tokens = sum(sum(label != IGNORE for label in t.labels) for t, _ in items)
        loss_sum, grad_norm = 0.0, 0.0
        if items:
            for mb in micro_batches([t for t, _ in items], config.tokens_per_micro_batch):
                batch = collate(mb, tokenizer.pad_token_id, "cuda")
                weights = torch.tensor([weight_of[id(t)] for t in mb], device="cuda")
                with torch.autocast("cuda", dtype=torch.float16):
                    loss = _policy_loss(peft_model, batch, weights, n_tokens)
                scaler.scale(loss).backward()  # type: ignore[no-untyped-call]
                loss_sum += loss.item()
            scaler.unscale_(optimizer)
            grad_norm = torch.nn.utils.clip_grad_norm_(trainable, config.max_grad_norm).item()
            scaler.step(optimizer)
            scaler.update()
            optimizer.zero_grad(set_to_none=True)
        torch.cuda.empty_cache()
        train_s = time.monotonic() - t1

        previous_served = served
        current = adapters / f"iteration-{iteration + 1}"
        peft_model.save_pretrained(current)
        torch.save(optimizer.state_dict(), out / "optimizer.pt")
        (out / STATE_FILE).write_text(json.dumps({"iteration": iteration + 1}) + "\n")
        served = _publish(config, server, current, iteration + 1, previous=previous_served)
        # Written after the checkpoint: a resumed run redoes an unfinished iteration from scratch.
        for group in groups:
            for record in group:
                writer.write(record)
                if judgments:
                    judgment_writer.write(
                        judgments[(record.task_id, record.variant, record.sample)]
                    )

        flat = [e for group in scored for e in group]
        entry = {
            "iteration": iteration,
            "outcome_reward": sum(e.outcome for e in flat) / len(flat),
            "strict_reward": sum(e.strict for e in flat) / len(flat),
            **(
                {
                    "judge_reward": sum(bool(j.verdict) for j in judgments.values())
                    / len(judgments),
                    "judge_no_verdict": sum(j.verdict is None for j in judgments.values()),
                    "judge_s": round(judge_s, 1),
                }
                if judgments
                else {}
            ),
            "mixed_groups": sum(len(set(g)) > 1 for g in rewards) / len(rewards),
            "trained_trajectories": len(items),
            "dropped_too_long": dropped,
            "trained_tokens": n_tokens,
            "loss": loss_sum,
            "grad_norm": grad_norm,
            "loss_scale": scaler.get_scale(),
            "rollout_s": round(rollout_s, 1),
            "train_s": round(train_s, 1),
            "total_s": round(time.monotonic() - t0, 1),
        }
        with (out / LOG_FILE).open("a") as log:
            log.write(json.dumps(entry) + "\n")
        logger.info("iteration", extra=fields(**entry, total=config.iterations))

    server.stop()
    del peft_model, model
    torch.cuda.empty_cache()
    final = adapters / f"iteration-{config.iterations}"
    merged = merge(config.base_model, config.revision, final, out / "merged")
    summary = {
        "config": config.model_dump(mode="json"),
        "iterations": config.iterations,
        "rollouts": len(read_traces(out / ROLLOUTS_FILE)),
        "final_adapter": str(final),
    }
    (out / "train_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return merged


def _publish(
    config: GRPOConfig, server: Server, adapter: Path, iteration: int, previous: str | None
) -> str:
    """Make the server sample from `adapter`; returns the model name to request."""
    if config.serving == "lora":
        name = f"policy-{iteration}"
        server.load_adapter(name, adapter, previous)
        return name
    server.stop()
    merged = merge(config.base_model, config.revision, adapter, config.output_dir / "serving")
    server.start(str(merged), "local", "policy")
    return "policy"
