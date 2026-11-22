"""Function-calling agent loop with a step limit and bounded retries."""

import hashlib
import json
import logging
import time
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, Field

from agent_verify.agent.backend import (
    Backend,
    BackendError,
    BackendErrorKind,
    ChatMessage,
    Completion,
    SamplingParams,
    Usage,
)
from agent_verify.env.records import World
from agent_verify.env.tools import ToolRegistry
from agent_verify.log import fields

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
You are an assistant that operates the user's phone through the tools provided.
Carry out the user's request by calling tools. Change only what the request asks for.
The current date and time are available from a tool; do not assume them.
If a device setting blocks an action the user asked for, you may change that setting.
If the request is ambiguous, impossible, or already done, do not guess and do not make changes; \
say so in your reply.
When you are done, reply to the user in plain text without calling a tool."""

Termination = Literal[
    "final_answer", "step_limit", "format_error", "timeout", "server_error", "context_overflow"
]

_FAILURE: dict[BackendErrorKind, Termination] = {
    "malformed": "format_error",
    "timeout": "timeout",
    "server": "server_error",
    "context_overflow": "context_overflow",
}


def derive_seed(*parts: object) -> int:
    """A stable 31-bit seed from any parts (Python's hash() is salted per process)."""
    digest = hashlib.sha256(":".join(map(str, parts)).encode()).digest()
    return int.from_bytes(digest[:4], "big") >> 1


class Episode(BaseModel):
    messages: list[ChatMessage]
    termination: Termination
    steps: int
    retries: int = 0
    backend_errors: list[str] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    final_state: World


def run_episode(
    backend: Backend,
    registry: ToolRegistry,
    initial_state: World,
    instruction: str,
    *,
    sampling: SamplingParams,
    seed: int,
    max_steps: int,
    max_retries: int,
    sleep: Callable[[float], None] = time.sleep,
) -> Episode:
    """Run one episode on a copy of `initial_state`. Never raises for model misbehaviour."""
    world = initial_state.snapshot()
    messages = [
        ChatMessage(role="system", content=SYSTEM_PROMPT),
        ChatMessage(role="user", content=instruction),
    ]
    tools = registry.schemas()
    usage = Usage()
    errors: list[str] = []
    retries = 0
    for step in range(max_steps):
        completion: Completion | None = None
        for attempt in range(max_retries + 1):
            try:
                completion = backend.complete(
                    messages, tools, sampling, derive_seed(seed, step, attempt)
                )
                break
            except BackendError as exc:
                errors.append(f"step {step} attempt {attempt}: {exc.kind}: {exc.message}")
                logger.warning(
                    "model call failed", extra=fields(kind=exc.kind, step=step, attempt=attempt)
                )
                if exc.kind == "context_overflow" or attempt == max_retries:
                    return Episode(
                        messages=messages,
                        termination=_FAILURE[exc.kind],
                        steps=step,
                        retries=retries,
                        backend_errors=errors,
                        usage=usage,
                        final_state=world,
                    )
                retries += 1
                if exc.kind in ("timeout", "server"):
                    sleep(2.0**attempt)
        assert completion is not None
        usage.prompt_tokens += completion.usage.prompt_tokens
        usage.completion_tokens += completion.usage.completion_tokens
        messages.append(
            ChatMessage(
                role="assistant", content=completion.content, tool_calls=completion.tool_calls
            )
        )
        if not completion.tool_calls:
            return Episode(
                messages=messages,
                termination="final_answer",
                steps=step + 1,
                retries=retries,
                backend_errors=errors,
                usage=usage,
                final_state=world,
            )
        for call in completion.tool_calls:
            result = registry.call(world, call.name, call.arguments)
            content = json.dumps(result.model_dump(exclude_none=True), separators=(",", ":"))
            messages.append(ChatMessage(role="tool", content=content, tool_call_id=call.id))
    return Episode(
        messages=messages,
        termination="step_limit",
        steps=max_steps,
        retries=retries,
        backend_errors=errors,
        usage=usage,
        final_state=world,
    )
