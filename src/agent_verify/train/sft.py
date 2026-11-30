"""LoRA supervised fine-tuning on accepted agent trajectories, as a plain PyTorch loop.

LoRA learns a low-rank correction W + (alpha / r) B A to each projection of the attention and
MLP blocks; the base weights stay frozen. On a V100 (no fast bfloat16) the frozen base is
fp16, LoRA weights are fp32, the forward pass runs under fp16 autocast, and a GradScaler
keeps small gradients from underflowing. The loss is next-token cross-entropy on the
assistant's tokens only (every assistant turn of the conversation); system, user and tool
messages are context. Each optimizer step averages over all target tokens of the step.
"""

import json
import logging
import math
import random
import time
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import torch
from peft import LoraConfig, PeftModel, get_peft_model
from pydantic import BaseModel, ConfigDict, Field
from torch.amp.grad_scaler import GradScaler
from transformers import AutoModelForCausalLM, AutoTokenizer
from transformers.tokenization_utils_base import PreTrainedTokenizerBase

from agent_verify.analysis.score import score_all
from agent_verify.env.toolbox import default_registry
from agent_verify.log import fields
from agent_verify.run.runner import RUN_FILE, TRACES_FILE
from agent_verify.run.traces import TraceRecord, read_traces
from agent_verify.tasks.store import load_tasks
from agent_verify.train.data import Criterion, select, to_template_messages

logger = logging.getLogger(__name__)

IGNORE = -100
LORA_TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]


class TrainConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    source_run: Path
    """Run directory whose traces provide the trajectories."""
    criterion: Criterion
    output_dir: Path
    base_model: str
    revision: str
    per_task: int = Field(default=6, ge=1)
    lora_rank: int = 16
    lora_alpha: int = 32
    lora_dropout: float = 0.05
    learning_rate: float = 1e-4
    epochs: int = 2
    warmup_fraction: float = 0.05
    sequences_per_step: int = 16
    tokens_per_micro_batch: int = 8192
    max_length: int = 8192
    max_grad_norm: float = 1.0
    seed: int = 0


def load_train_config(path: Path) -> TrainConfig:
    with path.open("rb") as handle:
        return TrainConfig.model_validate(tomllib.load(handle))


@dataclass(frozen=True)
class Tokenized:
    input_ids: list[int]
    labels: list[int]


def _render(
    tokenizer: PreTrainedTokenizerBase,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    add_generation_prompt: bool,
) -> list[int]:
    tool_list: list[dict[Any, Any] | Callable[..., Any]] = list(tools)
    ids = tokenizer.apply_chat_template(
        messages, tools=tool_list, tokenize=True, add_generation_prompt=add_generation_prompt
    )
    # With tokenize=True and one conversation the result is a flat list of token ids; the
    # library's return type also covers the other argument combinations.
    if not isinstance(ids, list):
        raise TypeError(f"unexpected chat template output: {type(ids)}")
    out: list[int] = []
    for token in ids:
        if not isinstance(token, int):
            raise TypeError(f"unexpected token id: {token!r}")
        out.append(token)
    return out


def tokenize(
    record: TraceRecord, tokenizer: PreTrainedTokenizerBase, tools: list[dict[str, Any]]
) -> Tokenized:
    """Token ids of the whole conversation, with labels only on assistant turns.

    Each assistant turn is located by rendering the conversation up to it with a generation
    prompt (what the model saw) and through it (what it produced). Both renderings must be
    prefixes of the full conversation, or the labels would be misaligned.
    """
    messages = to_template_messages(record.messages)
    full = _render(tokenizer, messages, tools, add_generation_prompt=False)
    labels = [IGNORE] * len(full)
    for i, message in enumerate(messages):
        if message["role"] != "assistant":
            continue
        before = _render(tokenizer, messages[:i], tools, add_generation_prompt=True)
        through = _render(tokenizer, messages[: i + 1], tools, add_generation_prompt=False)
        if full[: len(through)] != through or through[: len(before)] != before:
            raise ValueError(f"{record.key}: chat template is not prefix-consistent")
        labels[len(before) : len(through)] = full[len(before) : len(through)]
    return Tokenized(full, labels)


def micro_batches(items: Sequence[Tokenized], tokens_per_micro_batch: int) -> list[list[Tokenized]]:
    """Greedy packing of length-sorted sequences into padded micro-batches."""
    batches: list[list[Tokenized]] = []
    current: list[Tokenized] = []
    for item in sorted(items, key=lambda t: len(t.input_ids)):
        if current and len(item.input_ids) * (len(current) + 1) > tokens_per_micro_batch:
            batches.append(current)
            current = []
        current.append(item)
    if current:
        batches.append(current)
    return batches


def collate(batch: Sequence[Tokenized], pad_id: int, device: str) -> dict[str, torch.Tensor]:
    width = max(len(t.input_ids) for t in batch)
    ids = torch.full((len(batch), width), pad_id, dtype=torch.long)
    labels = torch.full((len(batch), width), IGNORE, dtype=torch.long)
    mask = torch.zeros((len(batch), width), dtype=torch.long)
    for i, t in enumerate(batch):
        n = len(t.input_ids)
        ids[i, :n] = torch.tensor(t.input_ids)
        labels[i, :n] = torch.tensor(t.labels)
        mask[i, :n] = 1
    return {
        "input_ids": ids.to(device),
        "labels": labels.to(device),
        "attention_mask": mask.to(device),
    }


def lr_lambda(total_steps: int, warmup_steps: int) -> Callable[[int], float]:
    def factor(step: int) -> float:
        if step < warmup_steps:
            return (step + 1) / warmup_steps
        progress = (step - warmup_steps) / max(1, total_steps - warmup_steps)
        return 0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * progress))  # cosine down to 10%

    return factor


def load_tokenizer(model: str, revision: str) -> PreTrainedTokenizerBase:
    tokenizer = AutoTokenizer.from_pretrained(model, revision=revision)  # type: ignore[no-untyped-call]
    if not isinstance(tokenizer, PreTrainedTokenizerBase):
        raise TypeError(f"unexpected tokenizer type {type(tokenizer)}")
    return tokenizer


def build_dataset(config: TrainConfig) -> list[TraceRecord]:
    run = json.loads((config.source_run / RUN_FILE).read_text())
    tasks = load_tasks(Path(run["config"]["run"]["tasks_dir"]))
    scored = score_all(read_traces(config.source_run / TRACES_FILE), tasks)
    return select(tasks, scored, config.criterion, per_task=config.per_task, seed=config.seed)


def train(config: TrainConfig) -> Path:
    """Train a LoRA adapter, then merge it into the base weights; returns the merged dir."""
    out = config.output_dir
    out.mkdir(parents=True, exist_ok=True)
    random.seed(config.seed)
    torch.manual_seed(config.seed)
    records = build_dataset(config)
    (out / "examples.jsonl").write_text("".join(json.dumps(list(r.key)) + "\n" for r in records))
    tokenizer = load_tokenizer(config.base_model, config.revision)
    tools = default_registry().schemas()
    tokenized = [tokenize(r, tokenizer, tools) for r in records]
    kept = [t for t in tokenized if len(t.input_ids) <= config.max_length]
    logger.info(
        "dataset",
        extra=fields(criterion=config.criterion, examples=len(records), kept=len(kept)),
    )

    model = AutoModelForCausalLM.from_pretrained(
        config.base_model,
        revision=config.revision,
        torch_dtype=torch.float16,
        attn_implementation="sdpa",
    ).to("cuda")
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.config.use_cache = False
    lora = LoraConfig(
        r=config.lora_rank,
        lora_alpha=config.lora_alpha,
        lora_dropout=config.lora_dropout,
        target_modules=LORA_TARGETS,
        task_type="CAUSAL_LM",
    )
    model = get_peft_model(model, lora)
    trainable = [p for p in model.parameters() if p.requires_grad]
    for p in trainable:
        p.data = p.data.float()

    steps_per_epoch = math.ceil(len(kept) / config.sequences_per_step)
    total_steps = steps_per_epoch * config.epochs
    optimizer = torch.optim.AdamW(trainable, lr=config.learning_rate, weight_decay=0.0)
    scheduler = torch.optim.lr_scheduler.LambdaLR(
        optimizer, lr_lambda(total_steps, max(1, int(config.warmup_fraction * total_steps)))
    )
    scaler = GradScaler("cuda")
    rng = random.Random(config.seed)
    step = 0
    model.train()
    with (out / "train_log.jsonl").open("w") as log:
        for epoch in range(config.epochs):
            order = list(kept)
            rng.shuffle(order)
            for start in range(0, len(order), config.sequences_per_step):
                group = order[start : start + config.sequences_per_step]
                n_target = sum(sum(label != IGNORE for label in t.labels) for t in group)
                t0, loss_sum = time.perf_counter(), 0.0
                for mb in micro_batches(group, config.tokens_per_micro_batch):
                    batch = collate(mb, tokenizer.pad_token_id, "cuda")
                    with torch.autocast("cuda", dtype=torch.float16):
                        # num_items_in_batch: this micro-batch's share of the step's token mean.
                        loss = model(**batch, num_items_in_batch=n_target).loss
                    scaler.scale(loss).backward()
                    loss_sum += loss.item()
                scaler.unscale_(optimizer)
                grad_norm = torch.nn.utils.clip_grad_norm_(trainable, config.max_grad_norm).item()
                scaler.step(optimizer)
                scaler.update()
                optimizer.zero_grad(set_to_none=True)
                scheduler.step()
                step += 1
                entry = {
                    "step": step,
                    "epoch": epoch,
                    "loss": loss_sum,
                    "grad_norm": grad_norm,
                    "lr": scheduler.get_last_lr()[0],
                    "loss_scale": scaler.get_scale(),
                    "seconds": round(time.perf_counter() - t0, 2),
                }
                log.write(json.dumps(entry) + "\n")
                log.flush()
                logger.info("step", extra=fields(**entry, total=total_steps))
    model.save_pretrained(out / "adapter")
    summary = {
        "config": config.model_dump(mode="json"),
        "examples": len(records),
        "examples_trained": len(kept),
        "dropped_too_long": len(tokenized) - len(kept),
        "steps": total_steps,
    }
    (out / "train_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    del model
    torch.cuda.empty_cache()
    return merge(config.base_model, config.revision, out / "adapter", out / "merged")


def merge(base_model: str, revision: str, adapter: Path, out: Path) -> Path:
    """Fold the LoRA correction into the base weights, so vLLM can serve a plain model."""
    base = AutoModelForCausalLM.from_pretrained(
        base_model, revision=revision, torch_dtype=torch.float16
    )
    merged = PeftModel.from_pretrained(base, str(adapter)).merge_and_unload()
    merged.save_pretrained(out, safe_serialization=True)
    load_tokenizer(base_model, revision).save_pretrained(out)
    return out
