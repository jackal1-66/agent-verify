"""Backend for vLLM's OpenAI-compatible server (`vllm serve ... --enable-auto-tool-choice`)."""

import re
import time
from typing import Any, cast

import httpx
import openai

from agent_verify.agent.backend import (
    BackendError,
    ChatMessage,
    Completion,
    SamplingParams,
    ToolCallRequest,
    Usage,
)

# Tool-call syntax that a model emitted but the server-side parser did not turn into a call:
# Hermes-style tags (Qwen), Phi-4-mini's functools list, Granite's tag, and a bare JSON call
# object, which parsers miss when the model writes text before it.
_UNPARSED_TOOL_CALL = re.compile(
    r'<tool_call>|<\|tool_call\|>|functools\[|\{\s*"name"\s*:\s*"[^"]*"\s*,\s*"arguments"\s*:'
)


def _to_openai(message: ChatMessage) -> dict[str, Any]:
    payload: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        payload["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in message.tool_calls
        ]
    if message.tool_call_id is not None:
        payload["tool_call_id"] = message.tool_call_id
    return payload


class VLLMBackend:
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_s: float,
        http_client: httpx.Client | None = None,
        *,
        api_key: str = "unused",
        hosted: bool = False,
        rate_limit_waits: tuple[float, ...] = (5, 10, 20, 40, 60, 60, 60, 60),
    ) -> None:
        """`hosted`: a shared endpoint whose rate limit (HTTP 429) is waited out, with the given
        pauses, instead of counting as a failed call."""
        # Retries are done by the agent loop, which records them; the client must not add its own.
        self._client = openai.OpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=timeout_s,
            max_retries=0,
            http_client=http_client,
        )
        self._model = model
        self._rate_limit_waits = rate_limit_waits if hosted else ()

    def complete(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, object]],
        sampling: SamplingParams,
        seed: int,
    ) -> Completion:
        # Without tools (e.g. a judge), send neither field: servers reject tool_choice with no
        # tools.
        tool_fields: dict[str, Any] = {"tools": tools, "tool_choice": "auto"} if tools else {}
        try:
            for wait in (*self._rate_limit_waits, None):
                try:
                    response = self._client.chat.completions.create(
                        model=self._model,
                        # Payloads follow the OpenAI wire format; the SDK's TypedDicts add nothing.
                        messages=cast(Any, [_to_openai(m) for m in messages]),
                        **tool_fields,
                        temperature=sampling.temperature,
                        top_p=sampling.top_p,
                        max_tokens=sampling.max_tokens,
                        seed=seed,
                    )
                    break
                except openai.RateLimitError:
                    if wait is None:
                        raise
                    time.sleep(wait)
        except openai.APITimeoutError as exc:
            raise BackendError("timeout", str(exc)) from exc
        except openai.APIConnectionError as exc:
            raise BackendError("server", f"connection failed: {exc}") from exc
        except openai.BadRequestError as exc:
            if "context length" in str(exc) or "maximum context" in str(exc):
                raise BackendError("context_overflow", str(exc)) from exc
            raise BackendError("server", str(exc)) from exc
        except openai.APIStatusError as exc:
            raise BackendError("server", f"HTTP {exc.status_code}: {exc}") from exc

        if not response.choices:
            raise BackendError("server", "response has no choices")
        choice = response.choices[0]
        content = choice.message.content
        calls = [
            ToolCallRequest(id=c.id, name=c.function.name, arguments=c.function.arguments)
            for c in choice.message.tool_calls or []
            if c.type == "function"
        ]
        if choice.finish_reason == "length":
            raise BackendError("malformed", "output truncated at max_tokens")
        if not calls and content and _UNPARSED_TOOL_CALL.search(content):
            raise BackendError("malformed", f"unparsed tool call: {content[:200]!r}")
        usage = response.usage
        return Completion(
            content=content,
            tool_calls=calls,
            finish_reason=choice.finish_reason,
            usage=Usage(
                prompt_tokens=usage.prompt_tokens if usage else 0,
                completion_tokens=usage.completion_tokens if usage else 0,
            ),
        )
