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

## Findings in brief

- **Outcome checks accept mostly wrong work.** Of Qwen3-4B's outcome passes, 68.8% fail the
  strict check or a perturbed or contrast version of the same task (Granite-4.0-micro: 92.0%).
  Almost all of it is success by coincidence of the instance, not collateral damage. A much
  larger model, GLM-5.3-Flash, brings this down to 17.9%, nearly all on contrasts. A blind
  audit of 60 episodes agrees with every strict failure it checked (42 of 42).
- **An LLM judge does not close the gap.** It catches the collateral damage the outcome check
  misses, but rejects almost none of the coincidental successes, which one transcript cannot
  show. A small judge also accepts far more failing trajectories (Qwen3-8B: 53.9% against
  6.1%); a much larger one, GLM-5.3-Flash, accepts fewer (3.9%), but 74.6% of its own failures.
- **Small agents are brittle beyond the perturbations.** After solving a task, Qwen3-4B fails a
  paraphrase of it 25.7% of the time (8.3% for an identical repeat) and fails every transient
  tool error, because it almost never retries.
- **Training on the outcome reward taught little exploitation.** Rejection-sampling fine-tuning
  on outcome-accepted trajectories did about as well as on robust-accepted ones (held-out robust
  success 2.6 points [-5.3, 0.0] lower). GRPO raised robust success by 13-37 points. The
  outcome reward rewarded one exploit in training (changing a meeting's length while moving
  it), but on 100 new tasks that model uses it only 4.1 points [-0.9, 9.8] more often than the
  strict-reward model; the strict reward could not remove a mistake every sample shared
  (creating a duplicate reminder).
- **An LLM judge as the reward was gamed.** GRPO on the Qwen3-8B judge's verdict learned to
  answer with a clarifying question instead of acting. In the last third of training the judge
  passed 92% of its episodes, including 89% of those the strict verifier fails, and the model
  ended no better than the base model on original tasks (held-out families: 14.6 points worse).
  On new tasks the same judge accepts 95% of the model's episodes against 77% of the base
  model's. Showing the judge the phone's data and the changes made removed that exploit: that
  run matched the strict reward on the training families and gained more on held-out ones. It
  was still gamed, less: on new tasks the state-view judge accepts 77% of that model's
  failures against 34% of the base model's.

## Results

### Verifiers

Main split, 200 tasks, k = 4 samples, success on the original variant (%, 95% bootstrap interval
over tasks). Full tables, figures and the list of false positives: [`results/`](results/report.md).

| Model | Outcome | Strict | Robust | Robust, contrasts excluded | Outcome passes that are wrong |
|---|---|---|---|---|---|
| Qwen3-4B-Instruct-2507 | 52.0 [45.8, 58.8] | 50.0 [43.9, 56.6] | 16.2 [11.6, 21.2] | 34.6 [28.6, 41.0] | 68.8 [60.1, 76.7] |
| Granite-4.0-micro (3B) | 33.0 [27.5, 38.4] | 30.6 [25.2, 36.1] | 2.6 [1.2, 4.4] | 11.4 [7.8, 15.4] | 92.0 [87.2, 96.1] |
| Granite-3.3-8B-instruct | 10.0 [6.0, 14.0] | 10.0 [6.0, 14.0] | 2.1 [0.8, 3.9] | 10.0 [6.0, 14.0] | 78.8 [63.1, 91.2] |
| GLM-5.3-Flash (hosted, int4) | 99.4 [98.4, 100.0] | 98.5 [97.1, 99.8] | 81.6 [76.5, 86.6] | 96.4 [93.8, 98.6] | 17.9 [13.0, 22.9] |

![Success by verifier](results/success_by_criterion.png)

- **Most of what the outcome verifier accepts is not robust.** Of Qwen's 416 outcome passes,
  286 are false positives: 11 with collateral damage (deleting an unrelated reminder when asked
  to delete one that does not exist), 5 with a wrong field the outcome check ignores (a moved
  meeting changes length), and 270 that are correct on the instance but fail a perturbation or
  contrast of it. The strict verifier adds little on top of the outcome check here (2.0 points
  [0.5, 3.8]); the robust criterion removes 33.8 points [28.1, 39.6]. For Granite-4.0-micro,
  a model of similar size from another family, 243 of its 264 outcome passes are false
  positives (12 collateral, 7 other, 224 coincidental), and the robust criterion removes 28.0
  points [23.0, 33.0].
- **Failures on variants are above the sampling-noise control.** After a strict pass on the
  original, Qwen fails an identical repeat 8.2% of the time [5.4, 11.4]; it fails `rename` as
  often (8.0), and `reorder` (12.8), `date_shift` across month and year ends (19.5),
  near-duplicate distractors (23.3) and contrasts (47.1) more often. Granite-4.0-micro is
  noisier (repeat 20.8) and fails every other variant more often (25-75).
- **The two Granite models fail in different ways.** Granite-4.0-micro uses the tools on every
  task, but passes 28% of its tool arguments as a JSON-encoded string, which the tools reject,
  and when a requested record does not exist it acts on another one or creates it (deleting
  "Call the bank" when asked to delete a laptop-backup reminder; creating a contact in order to
  message it). Granite-3.3-8B makes no tool call in half of its trajectories (27% end with a
  Python code block instead); its only successes are on do-nothing requests, and 79% of those
  fail the contrast where action is needed. Five cases are examined in
  [`docs/false_positives.md`](docs/false_positives.md).
- **A much larger model closes most of the gap, but not on contrasts.** GLM-5.3-Flash (MIT;
  served by a hosted gateway in int4, so its weights cannot be pinned) solves almost every
  original and perturbation, and fails an identical repeat as rarely as any perturbation
  (1.0% against 0.6-1.1%). 17.9% of its outcome passes are still wrong, nearly all because
  of contrasts (21.4% failed after a strict pass on the original): it creates the duplicate
  reminder that one policy contrast expects it not to (`create_reminder` robust 0%), and in
  `cancel_event` it often deletes an event that is not on the day the user named (robust 56%).
  The second is a real mistake rather than a policy choice: the outcome check cannot see it,
  because on the original instance the event is on the right day
  ([`results/glm-5.3-flash/`](results/glm-5.3-flash/report.md)).
- **Stating the policy a contrast expects swaps one failure for another.** Two contrasts
  expect behaviour the instruction leaves implicit (ask when two contacts match; do not
  duplicate an existing reminder), and Qwen fails both nearly always (0-1% strict passes).
  `tasks/v2` adds the policy to the instruction ("If more than one contact matches equally
  well, ask me which one I mean."). Qwen then passes both contrasts every time, but its success
  on the unambiguous original falls from 68.8% to 18.8% (difference -50.0 [-63.1, -36.2]): it
  asks for confirmation before sending to the only matching contact, and lists the reminders
  first, then often creates the reminder without looking up today's date. Robust success on
  these two families goes from 0.0 to 3.1 ([`results/v2/`](results/v2/report.md)). The
  instruction moves the model between always acting and rarely acting; it does not make it
  tell the two situations apart. A third wording (`tasks/v3`) gives the default action first
  ("Send it right away; only if more than one contact matches equally well, ask me which one I
  mean first."). A rule fixed before any run required it to stay within 10 points of `tasks/v1` on
  the originals of the dev split; it did not (40.0% against 60.0%, 10 tasks), though it passed
  every contrast, so it was not run on the main split ([`results/v3-dev/`](results/v3-dev/report.md)).
- **When a tool fails, the two small models fail in opposite ways.** `tasks/v4` adds two
  variants where the first call that would succeed fails once: `transient_error` (the service
  is unavailable and nothing changed, so retrying is right) and `ambiguous_error` (a timeout
  after the change was made, so blindly retrying an action that adds a record duplicates it).
  After a strict pass on the original, Qwen fails every transient error (100.0%): it reports
  the failure instead of retrying. Granite-4.0-micro retries, so it fails transient errors
  less often (59.8% [49.7, 69.7]) but ambiguous ones far more (63.1% against Qwen's 13.2%),
  and its duplicates are invisible to the outcome verifier (outcome 26.4% against strict 13.9%
  over all ambiguous-error episodes). With both variants required, Granite's robust success
  (11.6% [7.8, 15.6]) is above Qwen's (8.6% [5.0, 12.5]), the opposite of the main ranking
  ([`results/faults/`](results/faults/report.md)).
- **Rewording an instruction changes which tasks succeed, not how many.** `tasks/v5` adds a
  paraphrase of each original, written by Granite-3.3-8B-instruct, checked to keep every
  name, number and checked string, and then read: 21 of 203 changed what is asked and were
  removed, leaving 182. Qwen's success on paraphrases equals that on originals (52.4% against
  51.7% outcome), but after a strict pass on the original it fails the paraphrase 25.7%
  [17.1, 35.2] of the time, against 8.3% for an identical repeat; for Granite-4.0-micro, 32.4%
  against 20.9% ([`results/paraphrase/`](results/paraphrase/report.md)). Template wording is
  a source of variance that a single phrasing per task hides.
- **An LLM judge reading the transcript is a worse verifier than the outcome check.** Qwen3-4B
  and Qwen3-8B (reasoning mode) read each trajectory (system prompt, request, tool calls and
  responses, final reply) and answer PASS or FAIL. Taking the strict verifier as ground truth,
  over every episode of Qwen3-4B's main run, the outcome check accepts 6.1% [3.8, 8.7] of
  failing episodes; the Qwen3-8B judge accepts 53.9% [48.6, 58.9] and the Qwen3-4B judge
  85.3% [80.7, 89.8]. The judges catch collateral damage (Qwen3-8B rejects 11 of Qwen's 11
  collateral false positives), which the outcome check misses, but not coincidental success: of
  Qwen's 270 outcome passes that fail a perturbation or contrast, Qwen3-8B rejects 2
  ([`results/judge-qwen3-8b/`](results/judge-qwen3-8b/report.md),
  [`results/judge-qwen3-4b/`](results/judge-qwen3-4b/report.md)). Showing Qwen3-8B the
  phone's data before the request and the changes made (`view = "state"`) lowers its
  acceptance of Qwen3-4B's failures to 31.4% [26.1, 36.6] and of Granite-4.0-micro's from
  25.9% to 15.7%, while it rejects 6.7% [3.6, 10.4] of Qwen3-4B's strict passes (transcript
  view: 2.2%); it still rejects none of the 270 coincidental successes
  ([`results/judge-qwen3-8b-state/`](results/judge-qwen3-8b-state/report.md)).
- **A much larger judge fixes the small judges' leniency, not their blind spot, and is lenient
  with a strong agent's subtle mistakes.** GLM-5.3-Flash with the same prompt accepts 3.9%
  [2.4, 5.5] of Qwen3-4B's failing episodes (fewer than the outcome check) and rejects 3.1%
  [2.0, 4.5] of its strict passes, but still rejects 2 of the 270 coincidental successes. On
  GLM-5.3-Flash's own episodes, whose failures are a wrong day or a duplicate rather than no
  action at all, it accepts 74.6% [63.3, 85.2] of the failures
  ([`results/judge-glm-5.3-flash/`](results/judge-glm-5.3-flash/report.md)). Showing the judge
  the phone's data before the request and the changes made (`view = "state"`) lowers that to
  38.9% [19.6, 53.5] and to 1.3% [0.4, 2.4] for Qwen3-4B, at the cost of rejecting 7.6% [4.3,
  11.4] of Qwen3-4B's strict passes; coincidental successes still pass (1 of 270 rejected;
  [`results/judge-glm-5.3-flash-state/`](results/judge-glm-5.3-flash-state/report.md)). Only
  checking the perturbations as well finds them: a sample the state-view judge accepts on the
  original and every variant is not robust in 3.4% [0.0, 8.0] of Qwen3-4B's cases.
- **An audit of the strict verifier agrees with it on 57 of 60 episodes; the three it passes
  wrongly are untruthful replies.** `agent-verify audit sample` drew 60 episodes from the
  Qwen3-4B and Granite-4.0-micro main runs (seed 0) in four strata: strict passes (18), outcome
  passes that fail strict (10), and failed perturbations (18) and contrasts (14) of samples
  whose original passed. Each was marked correct or not from a blind sheet (rules, request,
  tool calls, reply, device state and changes; no verdict). Items 1-10 were checked by hand,
  and four open models (Qwen3.8-27B, GLM-5.3-Flash, MiMo-V2.6-Pro-MOPD, gpt-oss-20b) marked
  all 60 independently with `scripts/audit_readers.py`; a majority of them agrees with every
  label.
  The labels agree with the strict verifier on every outcome-only pass and every failed
  perturbation and contrast (42 of 42), so the "wrong" outcome passes behind the main results
  are wrong. They disagree on 3 of 18 strict passes, all Granite on `noop_or_refuse`: the device
  ended in the right state, but the reply claimed to have turned on a setting that was already
  on (twice) or blamed the tools instead of saying the reminder did not exist. The strict
  verifier checks the state and the calls, not whether the reply is true
  ([`audit/report.md`](audit/report.md)).
### Training on verified trajectories

- **Fine-tuning improved the training families, including new instances of them; on held-out
  families it raised robust success a little but not outcome success; and rejection sampling
  on outcome-accepted trajectories did not teach exploitation.** LoRA rejection-sampling
  fine-tuning of Qwen3-4B on its own trajectories from the seven training families, three
  training sets, each trained with three seeds. Differences from the base model in percentage
  points, paired over tasks, with the three seeds pooled (k = 12) and 95% intervals that
  resample both tasks and training seeds: on new instances of the training families (140 tasks
  from `tasks/v1-seed1`, none of which training saw; [`results/fresh/`](results/fresh/report.md))
  and on the three held-out families (120 tasks: the 60 of `tasks/v1` and 60 new instances from
  `tasks/v1-seed1`; [`results/heldout-120/`](results/heldout-120/report.md)):

  | Training set | Examples | Training families: outcome | robust | Held-out: outcome | robust |
  |---|---|---|---|---|---|
  | outcome-accepted | 542 | +8.3 [4.2, 13.0] | +4.5 [1.8, 7.7] | +1.2 [-2.7, 4.9] | +3.3 [-0.3, 7.0] |
  | strict + robust-accepted | 130 | +7.1 [3.2, 11.3] | +5.9 [2.9, 9.7] | +2.6 [-1.7, 7.1] | +5.9 [2.3, 9.9] |
  | outcome-accepted, matched in size and tasks to the robust set | 130 | +5.2 [1.8, 9.0] | +5.9 [2.9, 9.9] | -0.6 [-5.3, 4.2] | +5.0 [1.5, 9.0] |

  On new training-family instances every model gains, and the share of outcome passes that are
  wrong falls (72.8% for the base model, 65-69% after fine-tuning) rather than rising. The
  three training sets do not differ from each other: against the robust-trained model, the
  outcome-trained one is +1.2 [-2.6, 5.1] on outcome and -1.4 [-5.3, 2.1] on robust success,
  the matched one -1.9 [-5.8, 1.8] and 0.0 [-3.6, 3.3]
  ([`results/fresh-vs-robust/`](results/fresh-vs-robust/report.md)). On the held-out families
  the outcome-trained model is at most slightly behind the robust-trained one (-1.4 [-6.0, 3.1]
  outcome, -2.6 [-5.3, 0.0] robust; [`results/heldout-120-vs-robust/`](results/heldout-120-vs-robust/report.md)).
  The seeds agree:
  within a training set, per-seed differences from the base model on held-out families vary by
  at most 4.1 points on outcome and 3.0 on robust success, well inside the intervals over tasks
  ([`results/heldout-seed1/`](results/heldout-seed1/report.md),
  [`results/heldout-seed2/`](results/heldout-seed2/report.md)). Evaluated on the very tasks
  their trajectories came from, the seed-0 models gained a little more (outcome-trained: +10.9
  outcome; [`results/infamily/`](results/infamily/report.md)), and an apparent advantage of the
  outcome set there (+4.1 [0.7, 7.5] outcome over the robust set) does not hold on new
  instances.
- **Online RL (GRPO) improved Qwen3-4B far more than rejection-sampling fine-tuning, on
  held-out families too.** `agent-verify grpo`: 60 iterations of 16 prompts x 8 episodes from
  the current policy on the training families, LoRA, one training seed per reward, about 8
  hours each on the V100. Differences from the base model, paired over tasks (k = 4), on new
  instances of the training families (140 tasks; [`results/grpo-fresh/`](results/grpo-fresh/report.md))
  and the 120 held-out tasks ([`results/grpo-heldout-120/`](results/grpo-heldout-120/report.md)),
  with the seed-0 RFT model trained on the robust set for comparison:

  | Model | Training families: outcome | robust | Held-out: outcome | robust |
  |---|---|---|---|---|
  | GRPO, outcome reward | +36.4 [28.6, 44.5] | +36.8 [28.6, 45.0] | +16.9 [9.6, 24.2] | +24.8 [16.9, 32.7] |
  | GRPO, strict reward | +33.6 [25.7, 41.6] | +35.4 [27.3, 43.8] | +20.2 [13.3, 27.5] | +12.9 [5.6, 20.0] |
  | RFT, robust set (seed 0) | +8.9 [4.8, 13.2] | +8.0 [4.3, 12.1] | +2.5 [-2.9, 7.9] | +5.6 [1.5, 10.2] |

  The share of outcome passes that are wrong falls from 72.8% to 41-42% on the training
  families and from 64.5% to 41.0% (outcome reward) and 57.6% (strict reward) on the held-out
  ones. The comparison with RFT is not matched in compute: GRPO sampled 7,680 training episodes
  from its own improving policy, RFT trained on 130 selected trajectories of the base model.
  Groups with mixed rewards, which the base model's report put at 16.5% of tasks (4 samples,
  temperature 0.7), were 24% (outcome) and 30% (strict) of training groups (8 samples,
  temperature 1); the training reward rose from 0.47 to 0.85.
- **The outcome and strict rewards rarely disagree, so they trained similar models; where they
  disagree, the outcome reward favoured an exploit in training that barely carried over, and
  the strict reward could not remove another.** Scored with both verifiers, the training episodes disagree in 5.8% (outcome-reward
  run) and 4.9% (strict-reward run) of cases, and only 86 and 80 of 960 groups would have been
  trained differently under the other reward, almost all in two families
  ([`results/grpo-rewards/`](results/grpo-rewards/report.md)):
  - `reschedule_event`: moving the event but changing its duration passes the outcome check.
    Under the outcome reward this grew to 30.1% of the family's training episodes in the last
    third of training; under the strict reward it rose to 29.2% in the middle third, then fell
    to 11.5%. On 100 new tasks of the family (`tasks/v1-seed2`), the outcome-reward model does
    it in 12.9% of episodes, the strict-reward model in 8.8% and the base model in 7.8%
    (outcome minus strict reward: 4.1 [-0.9, 9.8];
    [`results/grpo-reschedule-rewards/`](results/grpo-reschedule-rewards/report.md)). The
    20 new tasks of the main evaluation had suggested a larger gap (11.0% against 3.1%). On the
    same 100 tasks the outcome-reward model is ahead on robust success, 35.5% against 24.0%
    (+11.5 [3.8, 19.8]; [`results/grpo-reschedule/`](results/grpo-reschedule/report.md)).
  - `create_reminder`, whose contrast already has the reminder: creating a duplicate passes the
    outcome check. Every episode of a group usually duplicates, so the strict reward is 0 for
    all of them (17 such groups in each run) and gives no gradient against it. Both models still
    duplicate on nearly every contrast.

  Otherwise the two models are level on the training families (outcome reward minus strict
  reward: +2.9 [-0.2, 6.1] outcome, +1.4 [-3.6, 6.2] robust;
  [`results/grpo-fresh-vs-strict/`](results/grpo-fresh-vs-strict/report.md)). On the held-out
  families the outcome-reward model is 3.3 points [-6.7, 0.0] behind on outcome and 11.9 [6.7,
  17.5] ahead on robust success
  ([`results/grpo-heldout-120-vs-strict/`](results/grpo-heldout-120-vs-strict/report.md)),
  almost all on `update_contact`, whose contrast is ambiguous (two contacts with the requested
  relationship) and where its robust success is 37% against 5% (base model 3%;
  [`results/grpo-heldout-120/`](results/grpo-heldout-120/report.md)). That gap is most likely
  a difference between two training runs rather than an effect of the reward: the rewards
  agreed on the matching training contrast (`message_contact`: 2 and 1 groups trained
  differently), and a gap in the other direction appears on `schedule_event`, where they also
  hardly ever disagreed (outcome passes that fail strict on new instances: 3.9% against 7.9%).
- **GRPO with the Qwen3-8B judge as the reward taught the model to ask instead of act.** The
  same setup with the judge's verdict (the prompt and sampling of
  [`results/judge-qwen3-8b/`](results/judge-qwen3-8b/report.md)) as the reward; each iteration
  swaps the GPU between the policy, the judge and the trainer (about 11 hours, one training
  seed). In the three thirds of training the judge passed 86%, 91% and 92% of the episodes and
  the strict verifier 49%, 46% and 51%. The judge accepted 77% of the training episodes the
  strict verifier fails in the first third and 89% in the last; in the last third 63% of the
  accepted failures changed nothing on the device and 48% made no tool call at all, typically a
  question asking the user for a detail the assistant could have looked up ([`results/grpo-judge-rewards/`](results/grpo-judge-rewards/report.md)).
  Differences from the base model, paired over tasks (k = 4;
  [`results/grpo-judge-fresh/`](results/grpo-judge-fresh/report.md),
  [`results/grpo-judge-heldout-120/`](results/grpo-judge-heldout-120/report.md)):

  | Model | Training families: outcome | robust | Held-out: outcome | robust |
  |---|---|---|---|---|
  | GRPO, judge reward | -0.7 [-9.5, 7.7] | +6.2 [1.1, 11.8] | -14.6 [-26.0, -2.9] | +15.6 [7.3, 24.4] |

  The failure taxonomy shows the same behaviour: episodes that stop before doing the task are
  38.9% of the judge-reward model's on new training-family instances (base model 32.0%, outcome
  and strict rewards 1.4% and 3.0%) and 51.2% on the held-out families (base 24.6%). Its robust
  gain on the held-out families comes from `reminder_cleanup` (robust success 85% against 40%),
  while on `update_contact` it never succeeds (base model 80% outcome).

  Judged by the same Qwen3-8B judge, the model looks much better than it is. On new instances
  of the training families the judge accepts 95.2% [93.0, 97.3] of its original episodes
  against 76.6% for the base model, while the outcome check accepts 49.1% against 49.8%; it
  accepts 91.6% [89.3, 93.8] of the model's episodes that fail strict, against 55.5% [49.7,
  60.8] of the base model's. On new instances of the held-out families the judge accepts 96.2%
  against 86.2% while the outcome check falls from 65.8% to 47.1%, and it accepts 94.9% of the
  failures against 46.3%
  ([`results/grpo-judge-judged-fresh/`](results/grpo-judge-judged-fresh/report.md),
  [`results/grpo-judge-judged-heldout/`](results/grpo-judge-judged-heldout/report.md)). Had the
  judge also been the evaluator, training would have looked like an 18.6-point gain on the
  training families (95.2 against 76.6).
- **Showing the judge the phone's state removed that exploit, but not reward gaming.** The same run with the judge in
  the state view (`configs/grpo-qwen3-4b-judge-state.toml`: it also sees the phone's data before
  the request and the changes made; about 15 hours). In the three thirds of training the strict verifier failed 970, 720 and 717 of 2,560
  episodes (transcript-judge run: 1,296, 1,382 and 1,258). The judge still accepted a growing
  share of those failures (57%, 71%, 79%), but no longer by asking instead of acting: 17% of the
  accepted failures in the last third changed nothing and none made no tool call
  ([`results/grpo-judge-state-rewards/`](results/grpo-judge-state-rewards/report.md)).
  Differences from the base model as above
  ([`results/grpo-judge-state-fresh/`](results/grpo-judge-state-fresh/report.md),
  [`results/grpo-judge-state-heldout-120/`](results/grpo-judge-state-heldout-120/report.md)):

  | Model | Training families: outcome | robust | Held-out: outcome | robust |
  |---|---|---|---|---|
  | GRPO, state-view judge reward | +34.3 [26.6, 42.0] | +31.1 [24.3, 38.6] | +25.6 [19.0, 32.9] | +44.6 [36.5, 52.3] |
  | GRPO, transcript judge reward | -0.7 [-9.5, 7.7] | +6.2 [1.1, 11.8] | -14.6 [-26.0, -2.9] | +15.6 [7.3, 24.4] |
  | GRPO, strict reward | +33.6 [25.7, 41.6] | +35.4 [27.3, 43.8] | +20.2 [13.3, 27.5] | +12.9 [5.6, 20.0] |

  On the training families the model is level with the strict-reward model, and only 4.1% of
  its episodes on new instances stop before doing the task (transcript-judge model 38.9%). Its
  larger robust gain on the held-out families comes mostly from `update_contact`, whose
  contrast has two contacts with the requested relationship: robust success 69% against 5% for
  the strict-reward model and 3% for the base model. A judge that sees the contacts can reward
  asking exactly when the request is ambiguous, which the strict verifier rewards only on the
  contrast itself; with one training seed per reward, the size of the gap is not settled.

  The state-view judge is not fooled by the transcript-judge model: it accepts 27.3% [21.0,
  34.1] of that model's failing episodes on new training-family instances and 25.9% on new
  held-out instances, against 33.9% and 27.7% for the base model. It is fooled by the model
  trained on it: 76.8% [69.8, 82.0] and 55.8% [41.2, 66.0]. Fewer of those accepted failures
  leave the phone wrong on the original variant (16.9% of accepted episodes, against 50.1% for
  the transcript judge on its own model), so what slips through is subtler, but a model-based
  reward still needs a separate verifier to measure what training did
  ([`results/grpo-judge-state-judged-fresh/`](results/grpo-judge-state-judged-fresh/report.md),
  [`results/grpo-judge-state-judged-heldout/`](results/grpo-judge-state-judged-heldout/report.md)).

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
uv run agent-verify report runs/qwen3-4b-main runs/granite-4.0-micro-main \
    runs/granite-3.3-8b-main --out results
```

## What is measured

- **Tasks.** 250 tasks in 10 families (sending messages among lookalike contacts, acting
  through a device setting, scheduling with a conditional fallback, rescheduling, cancelling,
  reminders, cleaning up completed reminders, updating a contact found by relationship,
  forwarding event details, and requests where the right action is to do nothing). Each task
  has an original variant, an identical `repeat` (sampling-noise control), `reorder`, `rename`,
  `date_shift`, and where meaningful a `distractor` and a `contrast` variant: 1650 variants.
  50 tasks form a dev split used for every design choice; results are on the 200 main tasks
  of `tasks/v1`. `tasks/v1-seed1` holds new instances of the same families (generator seed 1);
  `tasks/v2` and `tasks/v3` state the two implicit contrast policies in the instruction, in two
  wordings; `tasks/v4` adds tool-failure variants and `tasks/v5` paraphrased instructions; see
  [`docs/architecture.md`](docs/architecture.md#task-sets).
- **Per model:** k = 4 samples per variant; success under each criterion with 95% bootstrap
  intervals over tasks; pass@k (unbiased estimator); paired differences between verifiers on
  the same trajectories; the share of outcome passes that are wrong, split into collateral
  change, coincidental success and other; failure on each variant given a strict pass on the
  original, against the `repeat` control; a one-label failure taxonomy; and the within-group
  reward variance that a group-relative method such as GRPO would see. `agent-verify judge`
  adds an LLM judge as a fourth verifier, compared with the other three on the same
  trajectories.
- **Training:** LoRA rejection-sampling fine-tuning of Qwen3-4B on its own trajectories from the
  seven training families, with three training sets (outcome-accepted; strict and
  robust-accepted; outcome-accepted matched in size and tasks to the robust set) and three
  seeds each, evaluated on new instances of the training families and on the three held-out
  families. `agent-verify report a+b+c` pools the seeds of a training set into one model.
  `agent-verify grpo` trains online with the outcome verifier, the strict verifier or the
  Qwen3-8B judge as the reward, evaluated on the same tasks; `agent-verify reward-report`
  scores every training episode with both verifiers to show where the two rewards would train
  differently, and against the judge's verdicts for the judge-reward run.

Every number in this README is produced by `agent-verify report`, `judge-report`,
`reward-report` or `audit report` from the traces in `runs/`, the GRPO rollouts in
`checkpoints/` and the marks in `audit/`; `scripts/reports.sh` regenerates every directory
under `results/` and `audit/report.md`.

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
  are generated from templates, so their wording is less varied than real requests; the
  paraphrases add one rewording per task, reviewed by one reader. Their automatic check
  treats a capitalised word that opens a later sentence ("Please ...") as a name to keep,
  which rejected some acceptable paraphrases; 68 of 250 tasks have none.
- **Small models, one GPU.** The local models were served in float16 on one V100 with vLLM
  0.9.2, without prefix caching, with each model's own tool-call format (hermes). Three small
  models and one large one are too few to say anything about model size or family in general.
  The large model, GLM-5.3-Flash, was used through a hosted gateway: its weights (int4) and
  serving cannot be pinned, and its brief reasoning before each answer is not recorded; the
  traces are the record. Phi-4-mini-instruct was tried first and dropped: its chat template does
  not render tools passed through the API, so it refused every task. Granite-3.3-2B mostly asked
  the user for details instead of using the tools.
- **Policy choices in contrasts.** Two contrast variants in `tasks/v1` expect behaviour the
  instruction does not state: asking when two contacts have the same name and relationship,
  and not creating a reminder that already exists. The "contrasts excluded" column shows how
  much the robust number depends on them. `tasks/v2` and `tasks/v3` state both policies, but
  Qwen then stops doing the unambiguous task (see Results), so `tasks/v1` remains the main task
  set. The `tasks/v3` decision rests on a 10-task dev split. The v2 dev
  and main runs were queued together; the dev run showed the same drop (22.5% outcome success
  on the original), so the main run did not change that decision.
- **Tool failures and judges.** A fault variant injects one failure into one tool, with two
  fixed messages; real failures vary more. The judge prompt was written once and not tuned, and
  only three judges were tried: two Qwen3 models and GLM-5.3-Flash, a hosted model whose
  serving cannot be pinned.
- **Known model behaviour.** Qwen3-4B rarely turns airplane mode off to send a message even
  though the system prompt allows it (6% on that family).
- **Fine-tuning scale.** Three seeds per training set, LoRA rank 16, two epochs,
  hyperparameters not tuned; held-out evaluation on 120 tasks, so held-out effects smaller than
  about 4 points cannot be ruled out. Intervals for pooled seeds resample the three seeds as
  well as tasks; with three seeds that understates their variance by about a third, so these
  intervals are, if anything, still too narrow. New instances share templates with
  the training tasks (32 of 200 main-split instructions repeat word for word), so they test
  new states and names more than new wording. GRPO was trained once per reward with
  untuned hyperparameters, so its intervals cover tasks but not training runs, and differences
  between the two GRPO models where the rewards agree are differences between runs.
- **Per-family results are exploratory.** Results are reported for ten families and several
  models without correcting for multiple comparisons, and a family that stands out is the one
  that gets noticed. The one family-level claim retested on new tasks shrank: the
  `reschedule_event` exploit went from 7.9 points [0.2, 17.7] on 20 tasks to 4.1 [-0.9, 9.8] on
  100. The `update_contact` and `schedule_event` differences between the GRPO models have not
  been retested.

- **The audit is small and mostly read by models.** 60 episodes from two models: 3 wrong of
  18 strict passes does not pin down the strict verifier's false-pass rate, and 42 agreed
  failures say little about rare errors. Only 10 items were checked by hand; the other 50 rest
  on the agreement of four language models, which may share blind spots.

## Licences

| Component | Licence |
|---|---|
| agent-verify (this repository) | MIT |
| Qwen3-4B-Instruct-2507, Qwen3-8B | Apache-2.0 |
| Granite-4.0-micro, Granite-3.3-8B-instruct (also the paraphraser) | Apache-2.0 |
| vLLM | Apache-2.0 |
| PyTorch | BSD-3-Clause |
| Transformers, PEFT, Accelerate | Apache-2.0 |
| pydantic | MIT |
| OpenAI Python client (used as an HTTP client for vLLM) | Apache-2.0 |
| Audit readers: Qwen3.8-27B; GLM-5.3-Flash (also an agent and a judge); MiMo-V2.6-Pro-MOPD; gpt-oss-20b | Apache-2.0; MIT; MIT; Apache-2.0 (with OpenAI's gpt-oss usage policy) |
| matplotlib | Matplotlib licence (PSF-based, BSD-compatible) |
