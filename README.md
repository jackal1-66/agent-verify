# agent-verify

Tool-using LLM agents are usually scored by an *outcome* check: does the requested effect exist
("a message to Alice was sent")? Such a check cannot see collateral damage (an unrelated event
deleted on the way), success that depends on an accident of the initial state (the right contact
happened to be first in the list), or shortcuts. agent-verify measures how often that happens.
Every trajectory is scored three ways: by an outcome verifier; by a strict verifier that compares
the full state diff with the expected one; and by a robust criterion that also requires the agent
to behave correctly on perturbed versions of the task (renamed people, reordered lists,
near-duplicate distractors, dates moved across month and year boundaries) and on contrast
versions where the correct action changes (a calendar conflict appears, the request becomes
ambiguous). It then asks whether training on outcome-verified trajectories teaches agents to
exploit the gap.

Developed with the assistance of AI coding tools.

<!-- RESULTS -->

## Installation

Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone <this repository> && cd agent-verify
uv sync                      # core: environment, tasks, runner, report
uv sync --extra train        # adds torch (CUDA 12.6 wheels), transformers, peft for fine-tuning
```

Serving models needs vLLM in its own environment (it pins its own torch). On a V100 (compute
capability 7.0) use vLLM 0.9.2 with torch 2.7.0+cu126; newer builds dropped Volta kernels.

```bash
python -m venv venv-vllm && venv-vllm/bin/pip install "vllm==0.9.2"
```

## Quick start

No GPU needed: a full run with the scripted fake backend, then the report.

```bash
uv run agent-verify tasks check --dir tasks/v1      # validate tasks, replay reference solutions
uv run agent-verify run configs/fake.toml           # resumable; rerunning skips finished episodes
uv run agent-verify report runs/fake-smoke --out results-fake
```

With a real model:

```bash
VLLM_VENV=venv-vllm scripts/serve_vllm.sh \
    Qwen/Qwen3-4B-Instruct-2507 cdbee75f17c01a7cc42f958dc650907174af0554 hermes &
uv run agent-verify run configs/qwen3-4b-main.toml
uv run agent-verify report runs/qwen3-4b-main runs/granite-3.3-8b-main --out results
```

## What is measured

- **Tasks.** 250 tasks in 10 families (sending messages among lookalike contacts, acting
  through a device setting, scheduling with a conditional fallback, rescheduling, cancelling,
  reminders, cleaning up completed reminders, updating a contact found by relationship,
  forwarding event details, and requests where the right action is to do nothing). Each task
  has an original variant, an identical `repeat` (sampling-noise control), `reorder`, `rename`,
  `date_shift`, and where meaningful a `distractor` and a `contrast` variant: 1650 variants.
  50 tasks form a dev split used for every design choice; results are on the 200 main tasks.
- **Per model:** k = 4 samples per variant; success under each criterion with 95% bootstrap
  intervals over tasks; pass@k (unbiased estimator); paired differences between verifiers on
  the same trajectories; the share of outcome passes that are wrong, split into collateral
  change, coincidental success and other; failure on each variant given a strict pass on the
  original, against the `repeat` control; a one-label failure taxonomy; and the within-group
  reward variance that a group-relative method such as GRPO would see.
- **Training:** LoRA rejection-sampling fine-tuning of Qwen3-4B on its own trajectories from the
  seven training families, once with those the outcome verifier accepts and once with those the
  strict and robust criteria accept, evaluated once on the three held-out families.

Every number in this README is produced by `agent-verify report` from the traces in `runs/`.

## Evaluating a new model

1. Serve it: `scripts/serve_vllm.sh <hf id> <revision> <vLLM tool-call parser>`. The model's
   chat template must render the `tools` passed through the API.
2. Copy `configs/qwen3-4b-main.toml`, set `[model] name` and the pinned `revision`, and a new
   `output_dir`. Optionally run the dev split first (`split = "dev"`).
3. `agent-verify run <config>`, then `agent-verify report <run dirs...> --out <dir>`.

## Adding a task family

Write a module in `src/agent_verify/tasks/families/` with `build(rng) -> list[Variant]`,
register it, regenerate into a new task directory, run `agent-verify tasks check`, and add
hand-written correct and incorrect trajectories to `tests/unit/tasks/test_family_verdicts.py`.
Details, including the rules that keep the generic perturbations valid, are in
[`docs/extending.md`](docs/extending.md).

## Documentation

- [`docs/related_work.md`](docs/related_work.md): ToolSandbox, τ-bench, AppWorld, LOOP, and how
  this tool differs.
- [`docs/architecture.md`](docs/architecture.md): data flow, packages, invariants.
- [`docs/extending.md`](docs/extending.md): adding tools, domains and task families.
- [`docs/false_positives.md`](docs/false_positives.md): five false positives examined by hand.
- [`CONTRIBUTING.md`](CONTRIBUTING.md), [`CHANGELOG.md`](CHANGELOG.md).

<!-- LIMITATIONS -->

## Licences

| Component | Licence |
|---|---|
| agent-verify (this repository) | MIT |
| Qwen3-4B-Instruct-2507 | Apache-2.0 |
| Granite-3.3-8B-instruct | Apache-2.0 |
| vLLM | Apache-2.0 |
| PyTorch | BSD-3-Clause |
| Transformers, PEFT, Accelerate | Apache-2.0 |
| pydantic | MIT |
| OpenAI Python client (used as an HTTP client for vLLM) | Apache-2.0 |
| matplotlib | Matplotlib licence (PSF-based, BSD-compatible) |
