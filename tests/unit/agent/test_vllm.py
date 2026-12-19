import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from agent_verify.agent.backend import BackendError, ChatMessage, SamplingParams, ToolCallRequest
from agent_verify.agent.vllm import VLLMBackend

Handler = Callable[[httpx.Request], httpx.Response]


def completion(message: dict[str, Any], finish_reason: str = "stop") -> dict[str, Any]:
    return {
        "id": "x",
        "object": "chat.completion",
        "created": 0,
        "model": "m",
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


def backend(handler: Handler) -> VLLMBackend:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return VLLMBackend("http://test/v1", "m", timeout_s=5, http_client=client)


MESSAGES = [
    ChatMessage(role="user", content="hi"),
    ChatMessage(
        role="assistant",
        tool_calls=[ToolCallRequest(id="a", name="get_settings", arguments="{}")],
    ),
    ChatMessage(role="tool", content='{"ok":true}', tool_call_id="a"),
]


def complete(handler: Handler) -> Any:
    return backend(handler).complete(MESSAGES, [{"type": "function"}], SamplingParams(), seed=7)


def test_request_payload_and_tool_call_parsing() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        call = {
            "id": "c1",
            "type": "function",
            "function": {"name": "search_contacts", "arguments": '{"query": "ana"}'},
        }
        message = {"role": "assistant", "content": None, "tool_calls": [call]}
        return httpx.Response(200, json=completion(message, "tool_calls"))

    result = complete(handler)
    assert (seen["seed"], seen["tool_choice"], seen["model"]) == (7, "auto", "m")
    assert seen["messages"][1]["tool_calls"][0]["function"]["name"] == "get_settings"
    assert seen["messages"][2]["tool_call_id"] == "a"
    assert [(c.name, c.arguments) for c in result.tool_calls] == [
        ("search_contacts", '{"query": "ana"}')
    ]
    assert result.usage.completion_tokens == 5


@pytest.mark.parametrize(
    ("message", "finish_reason"),
    [
        ({"role": "assistant", "content": "partial"}, "length"),
        ({"role": "assistant", "content": '<tool_call>{"name": "x"'}, "stop"),
        ({"role": "assistant", "content": 'functools[{"name": "x"}]'}, "stop"),
        ({"role": "assistant", "content": '<|tool_call|>[{"name": "x"'}, "stop"),
        (
            {
                "role": "assistant",
                "content": 'Sure.\n\n[{"name": "get_current_datetime", "arguments": {}}]',
            },
            "stop",
        ),
    ],
)
def test_malformed_outputs(message: dict[str, Any], finish_reason: str) -> None:
    with pytest.raises(BackendError) as info:
        complete(lambda r: httpx.Response(200, json=completion(message, finish_reason)))
    assert info.value.kind == "malformed"


@pytest.mark.parametrize(
    ("response", "kind"),
    [
        (httpx.Response(500, json={"error": "boom"}), "server"),
        (httpx.Response(503, json={"error": "busy"}), "server"),
        (
            httpx.Response(400, json={"message": "This model's maximum context length is 8192"}),
            "context_overflow",
        ),
        (httpx.Response(400, json={"message": "bad tool schema"}), "server"),
    ],
)
def test_http_errors(response: httpx.Response, kind: str) -> None:
    with pytest.raises(BackendError) as info:
        complete(lambda r: response)
    assert info.value.kind == kind


def test_prose_mentioning_names_is_not_malformed() -> None:
    message = {"role": "assistant", "content": 'Your contact "name" is Ana; no arguments needed.'}
    result = complete(lambda r: httpx.Response(200, json=completion(message)))
    assert result.tool_calls == [] and result.content == message["content"]


def test_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(BackendError) as info:
        complete(handler)
    assert info.value.kind == "timeout"


def test_connection_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(BackendError) as info:
        complete(handler)
    assert info.value.kind == "server"


def test_hosted_backend_waits_out_rate_limits_and_sends_the_key() -> None:
    answers = [429, 429, 200]
    keys: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        keys.append(request.headers["authorization"])
        status = answers.pop(0)
        if status == 429:
            return httpx.Response(429, json={"error": {"message": "slow down"}})
        return httpx.Response(200, json=completion({"role": "assistant", "content": "done"}))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    hosted = VLLMBackend(
        "http://test/v1", "m", 5, client, api_key="k", hosted=True, rate_limit_waits=(0, 0)
    )
    assert hosted.complete(MESSAGES, [], SamplingParams(), seed=1).content == "done"
    assert keys == ["Bearer k"] * 3

    answers[:] = [429, 429, 429]
    with pytest.raises(BackendError) as error:
        hosted.complete(MESSAGES, [], SamplingParams(), seed=1)
    assert "429" in error.value.message

    answers[:] = [429]
    with pytest.raises(BackendError):  # a local server's 429 is an ordinary failed call
        backend(handler).complete(MESSAGES, [], SamplingParams(), seed=1)
    assert answers == []
