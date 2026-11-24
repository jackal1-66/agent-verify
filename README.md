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

I've developed this with the help of AI coding tools.

## Results

Main split, 200 tasks, k = 4 samples, success on the original variant (%, 95% bootstrap interval
over tasks). Full tables, figures and the list of false positives: [`results/`](results/report.md).

| Model | Outcome | Strict | Robust | Robust, contrasts excluded | Outcome passes that are wrong |
|---|---|---|---|---|---|
| Qwen3-4B-Instruct-2507 | 52.0 [45.8, 58.8] | 50.0 [43.9, 56.6] | 16.2 [11.6, 21.2] | 34.6 [28.6, 41.0] | 68.8 [60.1, 76.7] |
| Granite-3.3-8B-instruct | 10.0 [6.0, 14.0] | 10.0 [6.0, 14.0] | 2.1 [0.8, 3.9] | 10.0 [6.0, 14.0] | 78.8 [63.1, 91.2] |

![Success by verifier](results/success_by_criterion.png)

- **Most of what the outcome verifier accepts is not robust.** Of Qwen's 416 outcome passes,
  286 are false positives: 11 with collateral damage (deleting an unrelated reminder when asked
  to delete one that does not exist), 5 with a wrong field the outcome check ignores (a moved
  meeting changes length), and 270 that are correct on the instance but fail a perturbation or
  contrast of it. The strict verifier adds little on top of the outcome check here (2.0 points
  [0.5, 3.8]); the robust criterion removes 33.8 points [28.1, 39.6].
- **Failures on variants are above the sampling-noise control.** After a strict pass on the
  original, Qwen fails an identical repeat 8.2% of the time [5.4, 11.4]; it fails `rename` as
  often (8.0), and `reorder` (12.8), `date_shift` across month and year ends (19.5),
  near-duplicate distractors (23.3) and contrasts (47.1) more often.
- **Granite-3.3-8B succeeds only by doing nothing.** Half of its trajectories make no tool call
  at all (27% end with a Python code block instead), and those that do rarely finish the task;
  its only successes are on do-nothing requests, and 79% of those fail the contrast where
  action is needed.
  Five cases are examined in [`docs/false_positives.md`](docs/false_positives.md).
- **Fine-tuning improved the training families but did not transfer to held-out ones, and
  training on outcome-accepted trajectories did not teach exploitation.** LoRA
  rejection-sampling fine-tuning of Qwen3-4B on its own trajectories from the seven training
  families. Differences from the base model in percentage points, paired over tasks, on the
  training families (140 tasks, the same tasks the trajectories came from;
  [`results/infamily/`](results/infamily/report.md)) and on the three held-out families
  (60 tasks; [`results/heldout/`](results/heldout/report.md)):

  | Training set | Examples | Training families: outcome | robust | Held-out: outcome | robust |
  |---|---|---|---|---|---|
  | outcome-accepted | 542 | +10.9 [7.1, 14.8] | +7.1 [3.8, 11.1] | -1.2 [-9.6, 7.5] | +0.4 [-5.0, 5.0] |
  | strict + robust-accepted | 130 | +6.8 [3.9, 10.2] | +6.4 [3.0, 10.4] | +1.7 [-5.4, 9.2] | +2.9 [-2.1, 7.9] |
  | outcome-accepted, matched in size and tasks to the robust set | 130 | +5.9 [2.9, 9.3] | +5.0 [2.5, 7.9] | +2.9 [-2.5, 9.2] | +1.2 [-2.5, 5.4] |

  On the training families every model gains, and the share of outcome passes that are wrong
  falls (72.6% for the base model, 64-66% after fine-tuning) rather than rising. The robust and
  matched models do not differ (matched minus robust: -1.4 [-4.8, 1.6] robust success), because
  on the tasks the robust set covers, only 14 of its 130 trajectories would change; the robust
  set is small and 78% do-nothing tasks, since the base model rarely passes robustly elsewhere.
  The larger outcome set buys task success but not robustness: against the robust model, +4.1
  [0.7, 7.5] outcome and +0.7 [-2.1, 3.6] robust
  ([`results/infamily-vs-robust/`](results/infamily-vs-robust/report.md)). On held-out families
  no difference is detectable; effects smaller than about 5-8 points cannot be ruled out.
- **A group-relative method such as GRPO would get little signal from these rewards.** With 4
  samples per task, only 16.5% [11.5, 22.0] of Qwen's task groups have mixed outcome rewards
  and 5.5% [2.5, 9.0] mixed robust rewards; the rest contribute no gradient. Granite has no
  task with mixed outcome rewards. The mean within-group variance p(1-p) is 0.034 (outcome) and
  0.012 (robust).

## Installation

Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone <this repository> && cd agent-verify
uv sync                      # core: environment, tasks, runner, report
uv sync --extra train        # adds torch (CUDA 12.6 wheels), transformers, peft for fine-tuning
uv sync --extra train-cpu    # the same with CPU-only torch: enough for type checking and tests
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

## Limitations

- **Simulated environment.** Tools, records and the clock are a deterministic simulation;
  real APIs have latency, partial failures and side effects that are not modelled. Instructions
  are generated from templates, so their wording is less varied than real requests.
- **Small models, one GPU.** Both models were served in float16 on one V100 with vLLM 0.9.2,
  without prefix caching. The two models are of different sizes (4B and 8B) and families, so
  their comparison says nothing about size. Phi-4-mini-instruct was tried first and dropped:
  its chat template does not render tools passed through the API, so it refused every task.
  Granite-3.3-2B mostly asked the user for details instead of using the tools.
- **Policy choices in contrasts.** Two contrast variants expect behaviour the instruction does
  not state: asking when two contacts have the same name and relationship, and not creating a
  reminder that already exists. Qwen fails all of them; the "contrasts excluded" column shows
  how much the robust number depends on that. The tasks were fixed on the dev split and not
  changed after the main results.
- **Known model behaviour.** Qwen3-4B rarely turns airplane mode off to send a message even
  though the system prompt allows it (6% on that family).
- **Fine-tuning scale.** One run per training set, LoRA rank 16, two epochs, hyperparameters not
  tuned; held-out evaluation on 60 tasks. The training-family evaluation uses the tasks the
  training trajectories came from, so its gains include fitting those instances, not only the
  families.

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
