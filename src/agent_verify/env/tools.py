"""Tool registration, JSON-schema generation and safe dispatch.

A tool is a plain function whose first parameter is the `World` it acts on. Its remaining
parameters, with their type hints and `Field` descriptions, define the arguments the agent may
pass; the first paragraph of its docstring is the description shown to the agent.
"""

import inspect
import json
from collections.abc import Callable, Mapping
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, ValidationError, create_model
from pydantic_core import to_jsonable_python

from agent_verify.env.records import World

ErrorCode = Literal[
    "unknown_tool",
    "invalid_arguments",
    "not_found",
    "precondition_failed",
    "unavailable",
    "timeout",
]

ToolFunction = Callable[..., Any]
T = TypeVar("T")


class ToolError(Exception):
    """Raised by a tool when a call is valid in form but cannot be carried out.

    Tools must raise before mutating the world, so a failed call leaves the state unchanged.
    """

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code: ErrorCode = code
        self.message = message


def lookup(records: Mapping[str, T], key: str, kind: str) -> T:
    """Return `records[key]` or raise a `not_found` tool error naming the record kind."""
    try:
        return records[key]
    except KeyError:
        raise ToolError("not_found", f"no {kind} with id {key!r}") from None


class ToolErrorInfo(BaseModel):
    code: ErrorCode
    message: str


class ToolResult(BaseModel):
    ok: bool
    output: Any = None
    error: ToolErrorInfo | None = None

    @classmethod
    def failure(cls, code: ErrorCode, message: str) -> "ToolResult":
        return cls(ok=False, error=ToolErrorInfo(code=code, message=message))


class Tool:
    def __init__(self, function: ToolFunction) -> None:
        params = list(inspect.signature(function).parameters.values())
        if not params or params[0].name != "world":
            raise TypeError(f"tool {function.__name__} must take `world` as first parameter")
        fields: dict[str, Any] = {
            p.name: (p.annotation, ... if p.default is inspect.Parameter.empty else p.default)
            for p in params[1:]
        }
        self.function = function
        self.name = function.__name__
        self.description = inspect.cleandoc(function.__doc__ or "").split("\n\n")[0]
        self.arguments: type[BaseModel] = create_model(
            f"{self.name}_arguments",
            __config__=ConfigDict(extra="forbid"),
            **fields,
        )

    def schema(self) -> dict[str, Any]:
        """OpenAI-style function schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": _strip_titles(self.arguments.model_json_schema()),
            },
        }


def _strip_titles(schema: Any) -> Any:
    """Drop pydantic's auto-generated `title` keys; they repeat the field names and cost tokens.

    Keys of a `properties` mapping are argument names, not schema keywords, so an argument
    that is itself called `title` is kept.
    """
    if isinstance(schema, dict):
        return {
            k: (
                {name: _strip_titles(sub) for name, sub in v.items()}
                if k == "properties"
                else _strip_titles(v)
            )
            for k, v in schema.items()
            if k != "title"
        }
    if isinstance(schema, list):
        return [_strip_titles(v) for v in schema]
    return schema


def _describe(error: ValidationError) -> str:
    parts = []
    for item in error.errors(include_url=False):
        location = ".".join(str(part) for part in item["loc"]) or "arguments"
        parts.append(f"{location}: {item['msg']}")
    return "; ".join(parts)


class Fault(BaseModel):
    """A failure injected into the first call of `tool` that would succeed.

    `none`: the call has no effect and reports that the service is unavailable, so retrying is
    right. `applied`: the call takes effect but reports a timeout, so the agent cannot tell
    whether it happened; repeating it blindly does it twice.
    """

    model_config = ConfigDict(extra="forbid")

    tool: str
    effect: Literal["none", "applied"]


FAULT_ERRORS: dict[str, tuple[ErrorCode, str]] = {
    "none": ("unavailable", "The service is temporarily unavailable; nothing was changed."),
    "applied": (
        "timeout",
        "The request timed out before the service answered; it may or may not have been "
        "carried out.",
    ),
}


class ToolRegistry:
    def __init__(self, functions: list[ToolFunction] | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        for function in functions or []:
            self.register(function)

    def register(self, function: ToolFunction) -> None:
        tool = Tool(function)
        if tool.name in self._tools:
            raise ValueError(f"duplicate tool name: {tool.name}")
        self._tools[tool.name] = tool

    @property
    def names(self) -> list[str]:
        return list(self._tools)

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.schema() for tool in self._tools.values()]

    def with_fault(self, fault: Fault | None) -> "ToolRegistry":
        """This registry, or a fresh one that injects `fault` (it is stateful: one per episode)."""
        return self if fault is None else _FaultyRegistry(self, fault)

    def call(self, world: World, name: str, arguments: Mapping[str, Any] | str) -> ToolResult:
        """Run one tool call against `world`, returning a structured error for invalid calls."""
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult.failure("unknown_tool", f"no tool named {name!r}")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments) if arguments.strip() else {}
            except json.JSONDecodeError as exc:
                return ToolResult.failure("invalid_arguments", f"arguments are not JSON: {exc}")
        if not isinstance(arguments, Mapping):
            return ToolResult.failure("invalid_arguments", "arguments must be a JSON object")
        try:
            parsed = tool.arguments.model_validate(arguments)
        except ValidationError as exc:
            return ToolResult.failure("invalid_arguments", _describe(exc))
        # Pass the validated attribute values, not model_dump(), so nested types survive.
        kwargs = {field: getattr(parsed, field) for field in type(parsed).model_fields}
        try:
            output = tool.function(world, **kwargs)
        except ToolError as exc:
            return ToolResult.failure(exc.code, exc.message)
        return ToolResult(ok=True, output=to_jsonable_python(output))


class _FaultyRegistry(ToolRegistry):
    def __init__(self, base: ToolRegistry, fault: Fault) -> None:
        super().__init__()
        self._tools = base._tools
        self._fault = fault
        self._fired = False

    def call(self, world: World, name: str, arguments: Mapping[str, Any] | str) -> ToolResult:
        if self._fired or name != self._fault.tool:
            return super().call(world, name, arguments)
        # A call that would fail anyway (bad arguments, unknown id) fails as usual.
        if not super().call(world.snapshot(), name, arguments).ok:
            return super().call(world, name, arguments)
        self._fired = True
        if self._fault.effect == "applied":
            super().call(world, name, arguments)
        return ToolResult.failure(*FAULT_ERRORS[self._fault.effect])
