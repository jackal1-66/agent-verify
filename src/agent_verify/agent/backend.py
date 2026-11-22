"""Interface between the agent loop and a chat model with function calling."""

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


class ToolCallRequest(BaseModel):
    id: str
    name: str
    arguments: str
    """Raw JSON text produced by the model; validated by the tool registry, not here."""


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    tool_calls: list[ToolCallRequest] = Field(default_factory=list)
    tool_call_id: str | None = None


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0


class Completion(BaseModel):
    content: str | None
    tool_calls: list[ToolCallRequest]
    finish_reason: str | None = None
    usage: Usage = Field(default_factory=Usage)


class SamplingParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    temperature: float = Field(default=0.7, ge=0.0)
    top_p: float = Field(default=0.8, gt=0.0, le=1.0)
    max_tokens: int = Field(default=1024, ge=1)


BackendErrorKind = Literal["timeout", "server", "malformed", "context_overflow"]


class BackendError(Exception):
    """A failed model call. `malformed` means the model answered but the answer is unusable."""

    def __init__(self, kind: BackendErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind: BackendErrorKind = kind
        self.message = message


class Backend(Protocol):
    def complete(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, object]],
        sampling: SamplingParams,
        seed: int,
    ) -> Completion:
        """One chat completion. Raises `BackendError`; never returns a partial result."""
        ...
