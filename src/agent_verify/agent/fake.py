"""Scripted backends for tests and for exercising the pipeline without a GPU."""

from collections.abc import Callable, Iterable

from agent_verify.agent.backend import (
    BackendError,
    ChatMessage,
    Completion,
    SamplingParams,
    ToolCallRequest,
)

Policy = Callable[[list[ChatMessage], int], Completion]
"""Maps the conversation so far and the call's seed to a completion (or raises BackendError)."""


class FakeBackend:
    def __init__(self, policy: Policy) -> None:
        self._policy = policy

    def complete(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, object]],
        sampling: SamplingParams,
        seed: int,
    ) -> Completion:
        return self._policy(messages, seed)


def tool_call(name: str, arguments: str = "{}", call_id: str = "call_0") -> Completion:
    return Completion(
        content=None, tool_calls=[ToolCallRequest(id=call_id, name=name, arguments=arguments)]
    )


def answer(text: str) -> Completion:
    return Completion(content=text, tool_calls=[])


def scripted(outputs: Iterable[Completion | BackendError]) -> Policy:
    """Return the given outputs in order, one per call, whatever the conversation."""
    remaining = iter(outputs)

    def policy(messages: list[ChatMessage], seed: int) -> Completion:
        output = next(remaining)
        if isinstance(output, BackendError):
            raise output
        return output

    return policy


def smoke(failure_rate: float) -> Policy:
    """Read the clock, call a tool that does not exist, then answer.

    A fraction `failure_rate` of calls fails, chosen by the call's seed so runs are reproducible:
    half of the failures are malformed outputs, half timeouts.
    """

    def policy(messages: list[ChatMessage], seed: int) -> Completion:
        if (seed % 10_000) / 10_000 < failure_rate:
            raise BackendError("malformed" if seed % 2 else "timeout", "injected failure")
        turn = sum(m.role == "assistant" for m in messages)
        if turn == 0:
            return tool_call("get_current_datetime")
        if turn == 1:
            return tool_call("open_door", '{"door": "front"}')
        return answer("Done.")

    return policy
