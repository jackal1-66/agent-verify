# Architecture

```
tasks/families ──generate──▶ tasks/<set>/*.jsonl ┐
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
  record the manifest hash. Changing the generator for existing seeds means a new directory
  and a new `GENERATOR_VERSION`; older versions stay reproducible (`tasks generate
  --generator-version`), and a test regenerates every committed task set from its manifest.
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

- **robust, perturbations only**: the same without the `contrast` variants, which separates
  failures under perturbations that keep the correct behaviour from failures where the
  correct behaviour changes.

An outcome pass that is not a robust pass is a false positive, classified as *collateral*
(strict fails with collateral changes), *other* (strict fails otherwise) or *coincidental*
(strict passes on the original but some variant fails).

## Task sets

| Directory | Generator version, seed | Use |
|---|---|---|
| `tasks/v1` | 1, 0 | Main results; dev split for every design choice; source of the training trajectories |
| `tasks/v1-seed1` | 1, 1 | New instances of the same families, for evaluating fine-tuned models on tasks no training trajectory came from |
| `tasks/v2` | 2, 0 | `tasks/v1` with the policy expected by the `message_contact` and `create_reminder` contrasts stated in the instruction; the other eight families are byte-identical |

Task ids repeat across sets (`message_contact-001` exists in all three), so runs are compared
only with runs on the same set, or, for `tasks/v2`, on the families that did not change.

## Report

`agent-verify report <run dir>... --out <dir>` scores every trace again and writes `report.md`,
`summary.json`, figures and `false_positives.jsonl`:

- per run: success under each criterion, pass@k, paired differences between verifiers,
  the false-positive split, variant failures against the `repeat` control, the failure
  taxonomy and within-group reward variance, overall and per family;
- across runs (at most eight, one colour each): the difference of every later run from the
  first, paired over the task ids they share, with bootstrap intervals over those tasks;
- `dir1+dir2+dir3` combines runs of one model setup into one model. Runs on different task
  sets are concatenated (task ids prefixed with the set's directory name, e.g. 120 held-out
  tasks from `tasks/v1` and `tasks/v1-seed1`); runs on the same task set are pooled, with the
  samples renumbered (three seeds of a fine-tuned model become one model with k = 12). When a
  report has a pooled run, `seeds.csv` adds success and differences from the first run with
  intervals that resample training seeds as well as tasks: each resample draws a set of seeds
  per model and uses it for every drawn task, since a seed is one trained model;
- `--families a,b` restricts every run to those families before anything is computed, which is
  how held-out and training-family results are reported from the same runs.

Bootstrap resampling uses a fixed seed, so the same traces give byte-identical outputs.
`scripts/reports.sh` regenerates every report in `results/`.

## Training

`agent-verify train <config>` selects trajectories from a source run and fine-tunes with LoRA:

- `outcome`: trajectories on any variant that the outcome verifier accepts on that variant,
  at most `per_task` per task;
- `robust`: strict passes on any variant, from samples that are robust passes;
- `outcome_matched`: outcome-accepted trajectories with the same number per task as the
  `robust` selection, so that a comparison with it isolates the selection criterion from the
  amount and task mix of the data.

Only held-in families are used. The loss covers assistant turns only. The adapter is merged
into the base weights for serving, and its SHA-256 is the `revision` that evaluation configs
pin. The `seed` sets data subsampling, LoRA initialisation and example order; every training
config exists for seeds 0, 1 and 2.

## Failure handling in the agent loop

| Event | Handling | Recorded as |
|---|---|---|
| Invalid tool call (unknown tool, bad JSON, wrong types, failed precondition) | Structured error returned to the model, episode continues | tool message |
| Malformed model output (truncated, unparsed tool-call markup) | Resampled with a new seed, up to `max_retries` | `format_error` |
| Timeout, connection error, HTTP 5xx | Retried with exponential backoff | `timeout`, `server_error` |
| Context length exceeded | Not retried | `context_overflow` |
| Step limit reached | Episode ends | `step_limit` |
| Exception inside a tool (a bug) | Propagates and stops the run (resumable) | — |
