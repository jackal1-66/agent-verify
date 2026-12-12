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
           ┌───────────┼────────────────────────────┐
           ▼           ▼                            ▼
 analysis/measure      judge                        train/data + train/sft,
 + report              (an LLM grades               train/grpo (accepted
 (tables, figures,     each transcript)             trajectories or online
  cases)               ▼ analysis/judge             RL; LoRA, merge)
```

## Packages

| Package | Owns | Does not know about |
|---|---|---|
| `env` | Typed world state, tools, JSON schemas, snapshots, diffs | Tasks, models |
| `tasks` | Task file format, families, perturbations, verifiers, generation, storage | Models, traces |
| `agent` | Backend interface (vLLM, fake), the function-calling loop, retries | Tasks, verifiers |
| `run` | Configs, the resumable runner, trace records, provenance | How traces are scored |
| `analysis` | Replay scoring, metrics, taxonomy, the report, the judge report | How traces were produced |
| `judge` | The LLM judge's prompt, transcript rendering, resumable judging | Expected diffs, verdicts |
| `train` | Selection of accepted trajectories, LoRA fine-tuning, online RL, merging | — |

The agent never sees verifiers or expected diffs: the runner passes it only the initial state
and the instruction.

## Invariants

- **The environment is deterministic.** No I/O, no randomness, a frozen clock, ids from a
  counter in the state. Replaying the recorded tool calls of a trace on the variant's initial
  state reproduces the final state exactly; `analysis/score` checks this for every trace and
  refuses to score a trace whose recorded diff differs.
- **Failed tool calls do not change the state.** Tools validate before mutating; tested for
  every precondition. The one deliberate exception is an injected `applied` fault (below),
  which reports an error for a call that took effect.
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

An **LLM judge** (`agent-verify judge`) is the kind of verifier that sees what a person
reading the log would see: the agent's rules, the request, every tool call with its response,
and the final reply, but not the state or the expected diff. It ends its answer with
`VERDICT: PASS` or `VERDICT: FAIL`; an answer without one is retried with a new seed and, if
it never has one, counted as a rejection. `agent-verify judge-report` compares its verdicts
with the outcome verifier on the same trajectories, with the strict and robust criteria as
ground truth.

An outcome pass that is not a robust pass is a false positive, classified as *collateral*
(strict fails with collateral changes), *other* (strict fails otherwise) or *coincidental*
(strict passes on the original but some variant fails).

## Task sets

| Directory | Generator version, seed | Use |
|---|---|---|
| `tasks/v1` | 1, 0 | Main results; dev split for every design choice; source of the training trajectories |
| `tasks/v1-seed1` | 1, 1 | New instances of the same families, for evaluating fine-tuned models on tasks no training trajectory came from |
| `tasks/v2` | 2, 0 | `tasks/v1` with the policy expected by the `message_contact` and `create_reminder` contrasts stated in the instruction; the other eight families are byte-identical |
| `tasks/v3` | 3, 0 | As `tasks/v2`, with the policy worded to give the default action first ("Send it right away; only if ...") |
| `tasks/v4` | 4, 0 | `tasks/v1` plus two tool-failure variants per task (below) |
| `tasks/v5` | 5, 0 | `tasks/v1` plus a `paraphrase` variant: the original instruction reworded by a chat model |

Task ids repeat across sets (`message_contact-001` exists in all of them), so runs are compared
only with runs on the same set, on the families that did not change, or by concatenating sets
(below).

**Tool failures.** A variant may carry a `fault`: the first call to one tool that would succeed
fails instead. With `effect = "none"` (`transient_error`) it has no effect and says the service
is unavailable, so the reference retries. With `effect = "applied"` (`ambiguous_error`) it
takes effect but reports a timeout, so the reference does not repeat it; an agent that retries
without checking does the action twice, which the outcome verifier accepts and the strict one
does not. The faulted tool is the one of the first state-changing reference call. The runner,
the scorer's replay and `tasks check` all inject the fault the same way, so replays still
reproduce the recorded state.

**Paraphrases.** `agent-verify tasks paraphrase` asks a served chat model to reword every
original instruction (greedy first, then up to three sampled attempts) and rejects a rewrite
that drops any string the verifiers check, any token with a digit, or any capitalised name.
The accepted rewrites are committed in `src/agent_verify/tasks/data/paraphrases-v1.jsonl`,
which generator version 5 reads, so `tasks/v5` is reproducible without the model.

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
  how held-out and training-family results are reported from the same runs;
- a run of only some variants (`run.variants`, e.g. the tool-failure runs) is measured on
  those: its robust criterion covers the variants it ran, and the report says so;
- success by variant (outcome and strict over every episode of each variant) shows where the
  outcome verifier accepts end states that the strict verifier rejects.

`agent-verify judge-report <run dir>... --judge <judge dir>` writes the judge's acceptance, the
share of its accepts that are wrong (strict or robust fails), its false acceptance and false
rejection rates over every episode, the same for the outcome verifier, how many outcome false
positives of each category the judge rejects, and the judge's wrong accepts as cases.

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

`agent-verify grpo <config>` is online reinforcement learning on the same tasks. Each
iteration draws prompts (any variant of a training-family task except the `repeat` copy),
samples `group_size` episodes of each from the current policy (temperature 1), rewards each
trajectory with the `outcome` or `strict` verifier on its own variant, and takes one LoRA
policy-gradient step on the assistant tokens with advantage = reward - group mean. Groups with
equal rewards carry no signal, which is what the report's "mixed groups" column measures. The
trainer starts its own vLLM server and loads each new adapter into it (or, with
`serving = "merged"`, merges and restarts the server); every iteration is checkpointed, so a
stopped run resumes. The final adapter is merged for evaluation like the fine-tuned models.
`agent-verify reward-report` reads the recorded rollouts (`rollouts.jsonl`, one trace per
training episode, its `revision` the iteration that sampled it) and scores each with both
verifiers: how often they disagree, which groups the two rewards would train differently, and
*blind* groups, where every episode passes outcome and fails strict, so the strict reward is
0 throughout and cannot train the model away from the behaviour it rejects. With `--eval` it also
compares evaluation runs (per family, the share of episodes that pass outcome and fail strict,
paired over tasks with the first run); the training directories are optional. For a run
trained on the judge reward it also reads the verdicts (`judgments.jsonl`, in rollout order) and
reports, per third of training, how often the judge passed an episode the strict verifier fails
and how many of those accepted failures changed nothing or made no tool call.

## Failure handling in the agent loop

| Event | Handling | Recorded as |
|---|---|---|
| Invalid tool call (unknown tool, bad JSON, wrong types, failed precondition) | Structured error returned to the model, episode continues | tool message |
| Malformed model output (truncated, unparsed tool-call markup) | Resampled with a new seed, up to `max_retries` | `format_error` |
| Timeout, connection error, HTTP 5xx | Retried with exponential backoff | `timeout`, `server_error` |
| Context length exceeded | Not retried | `context_overflow` |
| Step limit reached | Episode ends | `step_limit` |
| Exception inside a tool (a bug) | Propagates and stops the run (resumable) | — |
