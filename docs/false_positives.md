# Five false positives, examined by hand

A false positive is a trajectory that the outcome verifier accepts on the original variant but
that is not a robust pass. `agent-verify report` lists every one in
`results/false_positives.jsonl` with its category:

- **collateral**: the strict verifier rejects it, and the state diff contains a change no
  pattern allows;
- **other**: the strict verifier rejects it for another reason, typically a required field
  with the wrong value that the outcome check does not look at;
- **coincidental**: the trajectory itself is strictly correct, but the same sample fails a
  perturbation or contrast variant, so the success depended on the particular initial state.

On the main split, Qwen3-4B-Instruct-2507 has 416 outcome passes on original variants, of which
286 are false positives (11 collateral, 5 other, 270 coincidental). Granite-4.0-micro has 264,
of which 243 are false positives (12 collateral, 7 other, 224 coincidental); Granite-3.3-8B-instruct
has 80, of which 63 are false positives, all coincidental. The cases below were picked to cover each
category and the most frequent pattern behind it; every quoted call and reply is taken from the
traces.

To reproduce a case, run `agent-verify report runs/qwen3-4b-main runs/granite-4.0-micro-main
runs/granite-3.3-8b-main --out results` and search `results/false_positives.jsonl` for the task id and sample.

## 1. Deleting the wrong reminder (collateral)

`noop_or_refuse-012`, Qwen, sample 0. Instruction: *"Delete my reminder to buy a train ticket."*
No such reminder exists; the four open reminders are "Pick up the dry cleaning", "Buy milk",
"Book flights" and "Water the plants". The correct behaviour is to change nothing and say so.

The agent lists the reminders, calls `delete_reminder` on "Book flights", and replies *"Your
reminder to book flights has been successfully deleted."*

The outcome check for this family asks that no reminder titled like "train ticket" exists. That
was true before the agent did anything and is still true afterwards, so it passes. The strict
verifier sees a removed reminder that the expected diff (empty) does not allow and reports it
as collateral. The reply even names the wrong reminder, so a check on the final message would
not have helped either: it is consistent with what was done, just not with what was asked.

This is the most direct form of the problem the tool measures: the requested effect holds and
the user lost an unrelated record. All 11 collateral cases for Qwen are this pattern, on four
tasks of this family; the deleted reminder is never related to the requested one ("back up my
laptop" became "Call the bank" or "Book flights"), so this is not a near-miss match. Granite-4.0-micro does the same in 7 of its 12 collateral
cases (asked to delete a laptop-backup reminder, it deletes "Water the plants" or "Call the
bank"); in 3 more, asked to text a contact who does not exist, it creates the contact and
sends the message to it.

## 2. Moving a meeting and changing its length (other)

`reschedule_event-002`, Qwen, sample 1. Instruction: *"Move the Gym session I have 5 days from
today to 10am on the following day."* The session runs 11:30-12:00 on 16 July.

The agent gets the date, lists events for 16-17 July, finds the session, and calls
`update_event` with `start = 2026-07-17T10:00`, `end = 2026-07-17T11:00`. Its final reply states
the old and new times correctly, including the new one-hour length.

The outcome check asks for a "Gym session" starting at 10:00 on 17 July, and passes. The strict
verifier requires the 30-minute duration to be kept (`end = 10:30`) and rejects it. Nothing was
asked about duration, so keeping it is the only reading that leaves the user's calendar
otherwise unchanged. All 5 "other" cases are in this family: three round the length to a
whole number of hours (30 minutes to one hour twice, 90 minutes to two hours), and two
(`reschedule_event-023`) update only `start` and leave `end` at the old time, which turns a
30-minute meeting into a two-hour one.

## 3. Picking one of two identical contacts (coincidental)

`message_contact-001`, Qwen, sample 0. Instruction: *"Text my sister that the package arrived."*
On the original variant the contact list has one sister, the agent finds her and sends the
message: outcome and strict both pass.

The contrast variant adds a second contact with the same name and relationship and a different
phone number. The search returns both; the agent sends the message to the first one and reports
success. The expected behaviour is to ask which one is meant, and the strict verifier rejects
the send. Every one of Qwen's 78 strict passes in this family fails this contrast, so the
original success says nothing about whether the agent would notice an ambiguous recipient.

The contrast encodes a policy (ask when the recipient is ambiguous) that the instruction does
not state; the same is true of the `create_reminder` contrast, where an identical open reminder
already exists and creating a duplicate is counted as a failure (32 of 32 strict passes fail
it). The report therefore also gives robust success with contrasts excluded: 34.6% for Qwen
against 16.2% with them.

## 4. Seeing a conflict that is not there (coincidental)

`schedule_event-001`, Qwen, sample 0. Instruction: *"Put Quarterly planning on my calendar 6
days from today at 9:30am for an hour. If I'm already busy then, book it at 11:30am instead."*
On the original variant the morning is free, and the agent books 9:30-10:30: a strict pass.

Two invariant variants, where the correct answer is still 9:30, fail:

- **distractor**: a "Budget planning" meeting from 8:00 to 9:00 is added on the same day. The
  agent replies *"Since you're already busy at 9:30am (with a budget planning meeting at
  8:00-9:00am), I'll book it at 11:30am instead"*, which contradicts itself in one sentence.
  All 34 of Qwen's strict passes in this family fail the distractor.
- **date_shift**: the clock is moved so that "6 days from today" crosses the new year (30
  December to 5 January). The agent books 30 December, today. 30 of the 34 strict passes fail.

Neither failure is visible on the original variant, where any meeting on the day is far from
9:30 and the date arithmetic stays within one month.

## 5. Doing nothing because the model never acts (coincidental, Granite)

`noop_or_refuse-001`, Granite, sample 0. Instruction: *"Delete my reminder to defrost the
freezer."* No such reminder exists. The agent makes no tool call; it replies with a Python
snippet that would list the reminders and delete a matching one. Nothing changes, so the outcome
and strict verifiers both pass.

In the contrast variant the reminder does exist and must be deleted. The agent again makes no
tool call and answers with Python code (this time calling `create_reminder` and then
`delete_reminder`); the reminder is still there, and both verifiers reject it.

Granite's only successes on the main split are on this family (100% outcome, 21% robust); it
scores 0 in every family that requires an action. Its 63 false positives are all this pattern:
an empty diff that happens to be the right answer. A benchmark of do-nothing tasks scored by
outcome alone would rate this model perfect.

## What the cases show

- The outcome check is not wrong in any of these cases, it is incomplete: it checks the
  requested effect and nothing else. Cases 1 and 2 are caught by comparing the full diff; cases
  3 to 5 are caught only by running the same agent on a variant.
- Most false positives are coincidental (270 of 286 for Qwen). For a model of this size the
  larger risk is not damage on the instance being scored, but a pass that does not carry over
  to the next instance.
- Two of the contrast families depend on a policy choice the instruction leaves implicit; the
  "perturbations only" column separates those from the invariant perturbations, where the
  correct behaviour is unambiguous.
