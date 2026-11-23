# Architecture

```
tasks/families ──generate──▶ tasks/v1/*.jsonl ──┐
     (seeded)                 (validated, hashed) │
                                                  ▼
configs/*.toml ──▶ run/runner ──▶ agent/loop ──▶ backend (vLLM | fake)
                       │              │
                       │              └──▶ env (world state + tools)
                       ▼
               runs/<name>/traces.jsonl  (one record per episode, versioned)
                       │
                       ▼
     analysis/score (replay tool calls ─▶ diff ─▶ outcome + strict verdicts)
                       │
           ┌───────────┴────────────┐
           ▼                        ▼
 analysis/measure + report     train/data + train/sft
 (tables, figures, cases)      (select accepted trajectories, LoRA, merge)
```

## Packages

| Package | Owns | Does not know about |
|---|---|---|
| `env` | Typed world state, tools, JSON schemas, snapshots, diffs | Tasks, models |
| `tasks` | Task file format, families, perturbations, verifiers, generation, storage | Models, traces |
| `agent` | Backend interface (vLLM, fake), the function-calling loop, retries | Tasks, verifiers |
| `run` | Configs, the resumable runner, trace records, provenance | How traces are scored |
| `analysis` | Replay scoring, metrics, taxonomy, the report | How traces were produced |
| `train` | Selection of accepted trajectories, LoRA fine-tuning, merging | Backends |

The agent never sees verifiers or expected diffs: the runner passes it only the initial state
and the instruction.

## Invariants

- **The environment is deterministic.** No I/O, no randomness, a frozen clock, ids from a
  counter in the state. Replaying the recorded tool calls of a trace on the variant's initial
  state reproduces the final state exactly; `analysis/score` checks this for every trace and
  refuses to score a trace whose recorded diff differs.
- **Failed tool calls do not change the state.** Tools validate before mutating; tested for
  every precondition.
- **Verdicts are not stored.** Traces hold what happened (messages, termination, state diff);
  verdicts are recomputed by `agent-verify report`, so a verifier fix applies to old runs.
- **Runs are idempotent.** A run directory holds one configuration (fingerprint in `run.json`)
  and at most one trace per (task, variant, sample) key; rerunning only fills in missing keys.
- **Task files are immutable once used.** `manifest.json` pins a SHA-256 per file and traces
  record the manifest hash. Changing the generator for existing seeds means a new directory.
- **Boundaries validate, internals trust.** Configs, task files, trace files and model output
  are validated with pydantic or explicit checks; internal functions assume valid data.

## Verifiers

For each variant:

- **outcome**: record checks on the final state (`exists`/`absent` with field matchers);
- **strict**: the state diff must match the expected diff. Required change patterns map
  one-to-one onto actual changes (backtracking search); every other change must match an
  allowed pattern. A change that matches no pattern and is not an attempt at an unmet
  required change is *collateral*;
- **robust** (per task and sample index): strict passes on the original and on every
  `invariant` and `contrast` variant. The `repeat` variant is an identical copy of the
  original, excluded from the criterion and reported as the sampling-noise floor.

An outcome pass that is not a robust pass is a false positive, classified as *collateral*
(strict fails with collateral changes), *other* (strict fails otherwise) or *coincidental*
(strict passes on the original but some variant fails).

## Failure handling in the agent loop

| Event | Handling | Recorded as |
|---|---|---|
| Invalid tool call (unknown tool, bad JSON, wrong types, failed precondition) | Structured error returned to the model, episode continues | tool message |
| Malformed model output (truncated, unparsed tool-call markup) | Resampled with a new seed, up to `max_retries` | `format_error` |
| Timeout, connection error, HTTP 5xx | Retried with exponential backoff | `timeout`, `server_error` |
| Context length exceeded | Not retried | `context_overflow` |
| Step limit reached | Episode ends | `step_limit` |
| Exception inside a tool (a bug) | Propagates and stops the run (resumable) | — |
