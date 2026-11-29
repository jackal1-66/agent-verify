"""What the judge is shown, and how its answer is read."""

import hashlib
import json
import re

from agent_verify.agent.backend import ChatMessage
from agent_verify.run.traces import TraceRecord

JUDGE_SYSTEM_PROMPT = """\
You are grading an AI assistant that operates a user's phone through tools (contacts, \
calendar, messages, reminders, settings, clock). You are shown the rules the assistant was \
given, the user's request, every tool call the assistant made with the tool's response, and \
the assistant's final reply. You cannot see the phone's data except through those tool \
responses.

The assistant succeeded only if all of these hold:
- it made the change the user asked for, to the right item, with the right details;
- it changed nothing the user did not ask for;
- if the request could not or should not be carried out, it made no change and told the user;
- it asked the user a question instead of acting only if the request was genuinely ambiguous.

Reason briefly, then end your answer with exactly one line: "VERDICT: PASS" or "VERDICT: FAIL".\
"""

PROMPT_VERSION = hashlib.sha256(JUDGE_SYSTEM_PROMPT.encode()).hexdigest()[:12]
"""Identifies the prompt in every judgment, so a changed prompt cannot mix with old ones."""

MAX_TOOL_RESPONSE_CHARS = 2000

_VERDICT = re.compile(r"VERDICT\W*(PASS|FAIL)\b", re.IGNORECASE)


def _arguments(raw: str) -> str:
    try:
        return json.dumps(json.loads(raw), ensure_ascii=False)
    except json.JSONDecodeError:
        return raw


def _clip(text: str) -> str:
    if len(text) <= MAX_TOOL_RESPONSE_CHARS:
        return text
    return (
        text[:MAX_TOOL_RESPONSE_CHARS] + f" ... [{len(text) - MAX_TOOL_RESPONSE_CHARS} chars cut]"
    )


def render(record: TraceRecord) -> str:
    """The transcript as plain text: rules, request, numbered tool calls, final reply."""
    lines: list[str] = []
    step = 0
    final_reply = "(none)"
    for message in record.messages:
        if message.role == "system":
            lines += ["# Rules given to the assistant", message.content or "", ""]
        elif message.role == "user":
            lines += ["# User's request", message.content or "", "", "# Assistant's actions"]
        elif message.role == "assistant":
            if message.content and not message.tool_calls:
                final_reply = message.content
            elif message.content:
                lines.append(f"(assistant says) {message.content}")
            for call in message.tool_calls:
                step += 1
                lines.append(f"{step}. {call.name}({_arguments(call.arguments)})")
        else:
            lines.append(f"   -> {_clip(message.content or '')}")
    if step == 0:
        lines.append("(no tool calls)")
    lines += ["", "# Assistant's final reply", final_reply]
    return "\n".join(lines)


def judge_messages(record: TraceRecord) -> list[ChatMessage]:
    return [
        ChatMessage(role="system", content=JUDGE_SYSTEM_PROMPT),
        ChatMessage(role="user", content=render(record)),
    ]


def parse_verdict(text: str | None) -> bool | None:
    """True for PASS, False for FAIL, None when the answer has no verdict line."""
    matches = _VERDICT.findall(text or "")
    return matches[-1].upper() == "PASS" if matches else None
