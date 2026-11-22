"""The default set of tools. Register a new domain's tools here."""

from agent_verify.env import calendar, clock, contacts, messaging, reminders, settings
from agent_verify.env.tools import ToolRegistry

DOMAINS = [clock, contacts, calendar, messaging, reminders, settings]


def default_registry() -> ToolRegistry:
    return ToolRegistry([function for domain in DOMAINS for function in domain.TOOLS])
