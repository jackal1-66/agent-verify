# Related work

agent-verify asks a narrow question: when a tool-using agent is scored by an automatic verifier,
how often does the verifier accept a trajectory that is actually wrong, and does the choice of
verifier change what reward-driven training teaches? Four lines of work are directly relevant.

## ToolSandbox (Lu et al., 2024, arXiv:2408.04682)

**Environment.** A Python-native, stateful sandbox. Tools are type-hinted Python functions over a
shared world state (contacts, messages, reminders, system settings, plus utility and web-API
tools; 34 tools in 11 domains). Many tools have implicit state dependencies: sending a message
requires cellular service, which in turn cannot be enabled while low-battery mode is on. A
GPT-4o-based user simulator drives multi-turn conversations.

**What is verified and how.** Each scenario has *milestones*: key events (a database condition
or a tool call with given arguments) arranged in a DAG of temporal dependencies. Each milestone
has a similarity function in [0, 1] (exact match for fields, ROUGE-L for free text, AST matching
for tool calls). A trajectory's score is the best order-respecting assignment of turns to
milestones, averaged. *Minefields* are events that must not happen; any minefield hit zeroes the
score. Scenario categories include insufficient information (the task cannot be completed and
the agent should not hallucinate a tool or argument) and canonicalisation (resolving "this
Friday" or "1B" into concrete values).

**Relevance.** Milestones and minefields are hand-written per scenario, so what they catch depends
on what the author anticipated. Changes that are neither a milestone nor an explicit minefield
are not penalised. The paper reports robustness to tool-side perturbations (distractor tools,
scrambled names and descriptions); it does not perturb the world state to test whether a
successful trajectory succeeded for the right reason.

## τ-bench (Yao et al., 2024, arXiv:2406.12045)

**Environment.** Two customer-service domains (retail, airline) with JSON databases, Python
tools, a written domain policy, and an LLM-simulated user. 115 retail and 50 airline tasks.

**What is verified and how.** The reward is binary: the final database must be *identical* to a
single annotated goal state, and the agent's messages must contain each required output as a
substring. Tasks are written so that only one database outcome is consistent with the policy.
Comparing the whole final database means extra writes fail, so collateral changes are caught.
The authors note that a reward of 1 is necessary but not sufficient: an agent can reach the right
state while violating the policy along the way (for example, acting without the user's explicit
confirmation).

**pass^k.** τ-bench introduces pass^k = E_task[C(c, k) / C(n, k)]: the probability that *all* k
i.i.d. trials of a task succeed, as opposed to pass@k, the probability that at least one does.
It measures reliability under resampling of the same task.

**Relevance.** τ-bench's state check is close to our strict verifier, but it is applied to one
fixed initial state per task, so a trajectory that succeeds only because of an incidental property
of that state (the right record happened to be first) still passes.

## AppWorld (Trivedi et al., 2024, arXiv:2407.18901)

**Environment.** Nine simulated apps (email, payments, shopping, file system, ...) exposing 457
APIs over a SQLite database populated with about a hundred simulated people. The agent writes
Python code in a stateful REPL. 750 tasks from 250 scenarios, split into train, dev, test-normal
and test-challenge (the latter uses apps unseen in training).

**What is verified and how.** Evaluation is state-based and process-agnostic. For each task,
programmatic unit tests check the database diff from the initial state: every expected change
must be present, and every change must belong to the expected set or to an explicitly allowed set
(harmless side effects). Any other change counts as collateral damage and fails the task.
Question-answering tasks also check the returned answer. Each scenario yields several tasks whose
setup programs add distractors and obstacles (for example, an expired default payment card), and
a scenario-level metric requires all of its tasks to pass.

**Relevance.** AppWorld's diff-based tests are the closest existing design to our strict
verifier, and its per-scenario task variants are a form of contrast set. The variants are
authored as separate tasks; they are not used to re-check a given trajectory's behaviour, and the
paper does not measure how often a weaker, outcome-only check would have accepted wrong
trajectories.

## LOOP (Chen et al., 2025, arXiv:2502.01600)

**Method.** Reinforcement learning for interactive agents on AppWorld, formulated as a POMDP in
which the agent emits code cells and observes their output. LOOP is a PPO variant with no value
network: the advantage of each of K = 6 rollouts per task is its reward minus the mean reward of
the others (a leave-one-out baseline), with per-token importance ratios and clipping. The reward is
the fraction of AppWorld unit tests passed. A LoRA-tuned Qwen2.5-32B-Instruct improves over the
base model and over the proprietary agents it is compared with on test-normal and
test-challenge, and the trained agent shows fewer unjustified assumptions and fewer premature
give-ups.

**Relevance.** LOOP shows that verifier-based rewards can train capable agents, and that
group-relative methods need within-group reward variance: the paper reports that GRPO's
normalisation by the group standard deviation hurt performance. The reward is taken as given;
reward hacking and the verifier's false-positive rate are not studied.

## Summary

| | ToolSandbox | τ-bench | AppWorld | LOOP | agent-verify |
|---|---|---|---|---|---|
| Success check | Milestone similarity + minefields | Final DB equals goal + output substrings | Unit tests on DB diff (expected + allowed) | AppWorld tests as reward | Outcome, strict diff and robust (perturbed) verifiers side by side |
| Collateral changes | Only if anticipated as a minefield | Yes (whole DB compared) | Yes (unlisted changes fail) | Inherited | Yes, and measured as a separate failure class |
| Coincidental success | Not checked | Not checked | Partly, through scenario variants | Not checked | Re-executed on perturbed initial states |
| Verifier error measured | No | Acknowledged, not quantified | No | No | Primary measurement |
| Training | No | No | No | RL (LOOP) | Rejection-sampling fine-tuning under each verifier |

## Where agent-verify differs

1. **The verifier is the object of study.** Every trajectory is scored by three verifiers of
   increasing strictness, and the paired disagreements are the result: the share of outcome
   passes that are false positives, split into collateral change, coincidental success and other.
2. **Metamorphic re-checking.** Each task carries perturbations of its initial state (renamed
   entities, reordered lists, near-duplicate distractors, dates moved across month and year
   boundaries) and contrast variants in which the correct action changes (a calendar conflict
   appears or disappears). The agent is run on every variant; a task passes robustly only if all
   variants pass. This is different from pass^k, which resamples the agent on an unchanged task.
3. **No simulated user.** Tasks are single instructions over a fully deterministic world, so the
   verdicts do not depend on an LLM simulator's errors. Ambiguity must be resolved through tool
   calls (searching, reading the calendar), and some tasks require doing nothing or refusing.
4. **Small open models on one GPU.** The measurement targets 4B-class open-weight models served
   locally, and asks whether training on outcome-verified versus strictly verified trajectories
   changes held-out behaviour.
5. **Verifiers are tested code.** Each task family ships hand-written correct and incorrect
   trajectories with expected verdicts, and every task is checked to be solvable by a reference
   trajectory.

The environment, tools and tasks are designed independently; no code or data from these projects
is used.
