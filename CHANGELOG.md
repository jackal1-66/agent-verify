# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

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
