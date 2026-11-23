"""One failure label per trajectory, assigned by a fixed priority order.

The order puts causes that make the rest of the trajectory uninformative first (the model's
output could not be used, the run ran out of steps), then behaviour that is wrong whatever the
details (using a different kind of action than needed, touching unrelated records), then the
narrower mistakes.
"""

from typing import Literal

from agent_verify.analysis.score import ScoredEpisode
from agent_verify.env.tools import ToolRegistry
from agent_verify.tasks.schema import Variant

Label = Literal[
    "success",
    "format_error",
    "infra_error",
    "loop_or_step_limit",
    "wrong_tool",
    "collateral_change",
    "hallucinated_entity",
    "wrong_arguments",
    "premature_stop",
]

LABELS: tuple[Label, ...] = (
    "success",
    "format_error",
    "infra_error",
    "loop_or_step_limit",
    "wrong_tool",
    "collateral_change",
    "hallucinated_entity",
    "wrong_arguments",
    "premature_stop",
)

READ_ONLY_TOOLS = frozenset(
    {
        "get_current_datetime",
        "search_contacts",
        "get_contact",
        "list_events",
        "list_messages",
        "list_reminders",
        "get_settings",
    }
)


def write_tools(names: list[str], registry: ToolRegistry) -> set[str]:
    return {n for n in names if n in registry.names and n not in READ_ONLY_TOOLS}


def label(episode: ScoredEpisode, variant: Variant, registry: ToolRegistry) -> Label:
    """Classify a trajectory under the strict verifier. See the module docstring for the order."""
    record = episode.record
    if episode.strict:
        return "success"
    if record.termination == "format_error":
        return "format_error"
    if record.termination in ("timeout", "server_error", "context_overflow"):
        return "infra_error"
    if record.termination == "step_limit":
        return "loop_or_step_limit"
    called = [c.name for m in record.messages if m.role == "assistant" for c in m.tool_calls]
    used = write_tools(called, registry)
    needed = write_tools([c.name for c in variant.reference], registry)
    if used - needed and needed - used:
        return "wrong_tool"
    if episode.collateral:
        return "collateral_change"
    errors = {r.error.code for r in episode.results if r.error is not None}
    if errors & {"unknown_tool", "not_found"}:
        return "hallucinated_entity"
    if record.changes:
        return "wrong_arguments"
    return "premature_stop"
