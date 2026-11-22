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
