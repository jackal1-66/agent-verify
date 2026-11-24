# Contributing

## Setup

```bash
uv sync --extra train-cpu      # full mypy and tests without a GPU; --extra train to fine-tune
uv run pre-commit install
```

Python 3.11+. Running models needs a vLLM server (see `scripts/serve_vllm.sh`); everything
else, including the integration test, runs on CPU with the fake backend.

## Checks

The same checks run in CI and in the pre-commit hooks:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy            # strict
uv run pytest -q       # unit + integration (fake backend)
```

## Conventions

- Small modules, type hints everywhere, no dead code. Comments explain *why*, not *what*.
- Validate at the boundaries (configs, task files, traces, model output); keep internals simple.
- Library code logs with `logging` and `agent_verify.log.fields(...)`; only the CLI prints.
- Every tool needs tests for its success and error paths; every task family needs
  hand-written correct and incorrect trajectories with expected verdicts
  (`tests/unit/tasks/test_family_verdicts.py`).
- Commits are small and self-contained, with an imperative subject line.

## Extending

- New tools or domains, new task families: see `docs/extending.md`.
- A new model: serve it with `scripts/serve_vllm.sh <model> <revision> <tool parser>`, copy
  `configs/qwen3-4b-main.toml`, change `[model]` (name and pinned revision) and `output_dir`,
  then `agent-verify run <config>` and `agent-verify report <run dirs...>`.
- Changing generators for existing seeds: bump `GENERATOR_VERSION` and write a new task
  directory (`tasks/v2`); never rewrite a task set that traces refer to.
