# Extending agent-verify

## Adding a tool

A tool is a function whose first parameter is the `World` it acts on. Its other parameters
become the tool's arguments: their type hints and `pydantic.Field` metadata produce the JSON
schema shown to the agent, and the same model validates the agent's arguments before the
function runs. The first paragraph of the docstring is the tool description.

```python
from typing import Annotated

from pydantic import Field

from agent_verify.env.records import Reminder, World
from agent_verify.env.tools import ToolError, lookup


def snooze_reminder(
    world: World,
    reminder_id: Annotated[str, Field(description="Reminder id, as returned by list_reminders.")],
    minutes: Annotated[int, Field(ge=1, le=1440)],
) -> Reminder:
    """Move a reminder's due time later by the given number of minutes."""
    reminder = lookup(world.reminders, reminder_id, "reminder")  # raises not_found
    if reminder.due is None:
        raise ToolError("precondition_failed", "reminder has no due time")
    ...
```

Add the function to the `TOOLS` list of its domain module (here `env/reminders.py`).

Rules every tool must follow:

- **Check before you mutate.** Raise `ToolError` for violated preconditions before changing the
  world, so a failed call leaves the state untouched. `tests/unit/env/test_registry.py` checks
  this property; add your failing calls to `test_failed_calls_leave_world_unchanged`.
- **Stay deterministic.** No I/O, randomness or wall-clock time. Use `world.now` for the current
  time and `world.new_id(prefix)` for new record ids.
- **Return records or JSON-compatible values.** Results are converted with
  `pydantic_core.to_jsonable_python` before being shown to the agent.
- **Let bugs raise.** Only `ToolError` is turned into an error result. Any other exception is a
  defect in the tool, and the harness lets it propagate rather than score it as an agent error.

Invalid calls (unknown tool, arguments that are not a JSON object, wrong types, missing or extra
fields) are rejected by the registry before the function runs.

## Adding a domain

1. Define the record type in `env/records.py` as a subclass of `Record`, and add a field to
   `World`: a `dict[str, YourRecord]` for a collection, or a single `YourRecord` for a singleton
   such as `Settings`. `env/diff.py` picks up both kinds automatically.
2. Write the tools in a new module `env/<domain>.py` ending with a `TOOLS` list.
3. Add the module to `DOMAINS` in `env/toolbox.py`.
4. Add unit tests in `tests/unit/env/` covering every tool's success and error paths.

## Adding a task family

A family is a module in `src/agent_verify/tasks/families/` with a function
`build(rng: random.Random) -> list[Variant]`. It returns the original variant first, followed by
any family-specific variants:

- `distractor` (kind `invariant`): the same task with a lookalike record that a careless agent
  would act on (a near-duplicate contact, the same event title on another day). The correct
  behaviour does not change.
- `contrast` (kind `contrast`): a state change that changes the correct behaviour (a calendar
  conflict appears, the request becomes ambiguous or already satisfied).

The generator adds the generic variants itself: `repeat` (an identical copy, used as a noise
control), `reorder`, `rename` and `date_shift`. For `rename` and `date_shift` to work, follow two
rules: refer to people only through contact names drawn by `WorldBuilder`, and phrase dates in
the instruction relative to today ("tomorrow", "on Friday", "in 3 days"), never as absolute
dates.

Each variant specifies:

- `outcome`: record checks on the final state (`exists`/`absent` with field matchers), i.e. what
  a typical outcome-only benchmark would check: the requested effect is present;
- `expected`: the full expected diff, as `required` and `allowed` change patterns. Every actual
  change must match a pattern; required patterns must each match a distinct change;
- `reference`: a tool-call sequence that solves the variant.

Use the helpers in `tasks/worldgen.py` (`exists`, `added`, `modified`, `removed`, `eq`,
`contains`, `regex`, `call`, ...). Register the module in `tasks/families/__init__.py`, then run:

```bash
agent-verify tasks generate --out tasks/v1
agent-verify tasks check --dir tasks/v1
```

`tasks check` replays every reference trajectory and requires it to pass both verifiers, and
requires the original's reference to fail every contrast variant. Finally, add hand-written
correct and incorrect trajectories with their expected verdicts to
`tests/unit/tasks/test_family_verdicts.py`. If the change alters the tasks produced for existing
seeds, bump `GENERATOR_VERSION` in `tasks/generate.py` and write the tasks to a new directory
(`tasks/v2`) rather than overwriting the old one.
