# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.5.0] - 2026-12-20

### Added

- GRPO with the Qwen3-8B judge in the state view as the reward
  (`configs/grpo-qwen3-4b-judge-state.toml`, `results/grpo-judge-state-{fresh,heldout-120,rewards}/`):
  the ask-instead-of-act exploit disappears, and the model matches the strict-reward model on
  the training families.
- The Qwen3-8B judge in the state view on the main runs (`configs/judge-qwen3-8b-state.toml`,
  `results/judge-qwen3-8b-state/`) and on the evaluation episodes of both judge-reward GRPO
  models and the base model (`configs/judge-qwen3-8b-state-grpo.toml`,
  `results/grpo-judge-state-judged-{fresh,heldout}/`): it accepts 77% of the failures of the
  model trained on it, against 34% of the base model's.
- GLM-5.3-Flash, a much larger model served by a hosted gateway, as an agent on the main split
  (`configs/glm-5.3-flash-main.toml`, `results/glm-5.3-flash/`): 17.9% of its outcome passes
  are wrong, against 68.8% for Qwen3-4B, nearly all on contrasts.
- `backend = "api"`: hosted OpenAI-compatible models, with the endpoint and key read from
  environment variables, and rate limits waited out.
- GLM-5.3-Flash as a judge of the Qwen3-4B, Granite-4.0-micro and GLM-5.3-Flash main runs, from
  the transcript and in the state view (`configs/judge-glm-5.3-flash{,-state}.toml`,
  `results/judge-glm-5.3-flash{,-state}/`).
- `view = "state"` for `agent-verify judge`: the judge also sees the phone's data before the
  request and the changes the assistant made.
- The Qwen3-8B judge's verdicts on the evaluation episodes of the judge-reward GRPO model and
  the base model (`configs/judge-qwen3-8b-grpo-judge.toml`,
  `results/grpo-judge-judged-{fresh,heldout}/`): the judge accepts 95-96% of the trained
  model's original episodes, against 49% and 47% for the outcome check.

## [0.4.0] - 2026-12-18

### Added

- `agent-verify audit sample` and `audit report`: a blind manual check of the strict
  verifier's labels. `audit/` holds a 60-episode sheet from the Qwen3-4B and
  Granite-4.0-micro main runs (seed 0), in four strata.
- The audit's labels and report (`audit/labels.csv`, `audit/report.md`): items 1-10 checked by
  hand, all 60 marked independently by four open models (`scripts/audit_readers.py`, marks in
  `audit/readers/`); `audit report` compares other readers with the labels and the strict
  verifier. The labels agree with strict on 57 of 60; the three strict passes marked wrong are
  untruthful replies on `noop_or_refuse` with the right final state.
- GRPO with an LLM judge's verdict as the reward (`reward = "judge"`, `judge_config`): each
  iteration swaps the GPU between the policy server, the judge and the trainer, and records
  the verdicts next to the rollouts; `configs/grpo-qwen3-4b-judge.toml` uses the Qwen3-8B judge.
- `agent-verify reward-report` reports, for a judge-reward run, how often the judge passed
  training episodes the strict verifier fails, and how many of those changed nothing or made no
  tool call.
- Results of GRPO with the Qwen3-8B judge as the reward (`results/grpo-judge-fresh/`,
  `results/grpo-judge-heldout-120/`, `results/grpo-judge-rewards/`): the judge's pass rate rose
  to about 90% while the strict one stayed near 50%, and the model learned to ask clarifying
  questions instead of acting.

## [0.3.1] - 2026-12-02

### Added

- `agent-verify reward-report`: both verifiers on every GRPO training episode (disagreements,
  groups the rewards train differently, groups the strict reward cannot train), and per-family
  outcome passes that fail strict in evaluation runs; `results/grpo-rewards/`. It also runs
  on evaluation runs alone.
- `tasks generate --families` generates only the named families; the manifest records them.
- `tasks/v1-seed2`: 125 new `reschedule_event` tasks, and the base and both GRPO models
  evaluated on them (`results/grpo-reschedule/`, `results/grpo-reschedule-rewards/`).

### Changed

- The README attributes the two GRPO models' held-out difference to the training runs rather
  than the reward. The `reschedule_event` duration exploit the outcome reward favoured in
  training is measured on 100 new tasks: 4.1 points [-0.9, 9.8] more often than the
  strict-reward model, smaller than the 20-task estimate. A limitation marks per-family
  results as exploratory.

## [0.3.0] - 2026-12-01

### Added

- `agent-verify grpo`: online RL (GRPO-style, LoRA) with the outcome or the strict verifier as
  the reward, resumable per iteration; results for both rewards on new instances of the
  training families and on the held-out families.
- An LLM judge as a fourth verifier: `agent-verify judge` and `judge-report`, with results for
  Qwen3-4B and Qwen3-8B as judges.
- Tool-failure variants (generator version 4, `tasks/v4`): a transient error that should be
  retried and an ambiguous error whose action already took effect.
- Paraphrased instructions (generator version 5, `tasks/v5`), checked automatically and
  reviewed; rejected paraphrases are kept with the reason and add no variant.
- `tasks/v3`, stating the contrast policies with the default action first; dev-split results.
- Held-out results on 120 tasks (the held-out families of `tasks/v1` and `tasks/v1-seed1`),
  with intervals that resample training seeds as well as tasks.
- `scripts/reports.sh`, which regenerates every directory under `results/`.

### Changed

- `report` concatenates runs on different task sets and reports success by variant.
- Requests without tools send no tool fields to the server.
- The README fine-tuning results use the 120 held-out tasks.

## [0.2.0] - 2026-11-25

### Added

- Task generator version 2 and `tasks/v2`, which state in the instruction the policy that the
  `message_contact` and `create_reminder` contrasts expect; `tasks generate
  --generator-version` reproduces older task sets, and a test regenerates every committed set.
- `tasks/v1-seed1`: new instances of every family, for evaluating fine-tuned models on tasks
  no training trajectory came from.
- `agent-verify report a+b+c` pools runs of the same setup into one model (e.g. the training
  seeds of a fine-tuned model).
- A `train-cpu` extra with CPU-only torch, used by CI for type checking and tests.
- Results for Granite-4.0-micro on the main split; for every training set trained with seeds
  1 and 2 on the held-out families; for the base and all fine-tuned models on new instances of
  the training families; and for Qwen3-4B on `tasks/v2`.

### Changed

- The main report includes Granite-4.0-micro, a model of similar size to Qwen3-4B.
- `docs/architecture.md` documents task sets, the report across runs and the training
  selections.

## [0.1.0] - 2026-11-23

First release.

### Added

- Deterministic simulated device: contacts, calendar, messaging, reminders, settings and clock,
  exposed as 18 tools with JSON schemas generated from typed signatures.
- Task schema (version 1) with outcome checks, expected state diffs and reference solutions;
  ten task families; generic perturbations (`repeat`, `reorder`, `rename`, `date_shift`) and
  family-specific `distractor` and `contrast` variants; 250 generated tasks in `tasks/v1`
  (50 dev, 200 main; three families held out from training).
- Outcome and strict verifiers, a robust criterion over variants, and `agent-verify tasks
  check`, which replays every reference solution and checks that contrasts are not vacuous.
- Agent loop with retries and termination labels; vLLM (OpenAI-compatible, native tool calling)
  and scripted fake backends.
- `agent-verify run`: TOML configs, resumable runs, versioned JSONL traces with provenance,
  structured logging.
- `agent-verify report`: success under each criterion with bootstrap intervals over tasks,
  unbiased pass@k, paired differences between verifiers and between models, false-positive
  split, conditional variant failures against a noise control, failure taxonomy, within-group
  reward variance, per-family tables, figures and a list of false-positive cases;
  `--families` restricts every run to a subset of families.
- `agent-verify train`: LoRA rejection-sampling fine-tuning on outcome-accepted,
  robust-accepted, or size- and task-matched outcome-accepted trajectories, with multi-turn
  assistant-only loss masking and adapter merging for serving.
- Results for Qwen3-4B-Instruct-2507 and Granite-3.3-8B-instruct on the main split, and five
  false positives examined by hand.
- Results for three fine-tuned Qwen3-4B models on the held-out and on the training families.
- CI (ruff, ruff format, strict mypy, pytest), pre-commit hooks and a uv lock file.
