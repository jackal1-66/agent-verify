"""File format of tasks: variants, verifier specifications and reference trajectories."""

from typing import Annotated, Any, Final, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from agent_verify.env.records import World
from agent_verify.env.tools import Fault

TASK_SCHEMA_VERSION: Final = 1


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Eq(Spec):
    op: Literal["eq"] = "eq"
    value: Any


class Contains(Spec):
    """Case-insensitive substring."""

    op: Literal["contains"] = "contains"
    value: str


class Regex(Spec):
    """Case-insensitive `re.search`."""

    op: Literal["regex"] = "regex"
    pattern: str


class Prefix(Spec):
    op: Literal["prefix"] = "prefix"
    value: str


class AnyValue(Spec):
    op: Literal["any"] = "any"


class AllOf(Spec):
    op: Literal["all"] = "all"
    of: list["Matcher"]


Matcher = Annotated[Eq | Contains | Regex | Prefix | AnyValue | AllOf, Field(discriminator="op")]


class RecordCheck(Spec):
    """`exists`: some record of the collection matches every field; `absent`: none does."""

    kind: Literal["exists", "absent"]
    collection: str
    where: dict[str, Matcher]


class ExpectedChange(Spec):
    """A pattern for one record-level change.

    For `added`, `fields` constrain the new record and `key` is usually left out because the id
    is chosen by the environment. For `modified`, `fields` lists the only fields allowed to change
    and constrains their new values. For `removed`, only `key` matters.
    """

    collection: str
    kind: Literal["added", "removed", "modified"]
    key: str | None = None
    fields: dict[str, Matcher] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _key_when_needed(self) -> "ExpectedChange":
        if self.kind != "added" and self.key is None:
            raise ValueError(f"{self.kind} change needs a key")
        return self


class ExpectedDiff(Spec):
    required: list[ExpectedChange] = Field(default_factory=list)
    allowed: list[ExpectedChange] = Field(default_factory=list)


class ToolCall(Spec):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


VariantKind = Literal["original", "control", "invariant", "contrast"]


class Variant(Spec):
    """One concrete version of a task.

    `invariant` variants keep the correct behaviour (renamed, reordered, shifted, distractors);
    `contrast` variants change it on purpose; the `control` variant repeats the original.
    """

    name: str
    kind: VariantKind
    instruction: str
    initial_state: World
    outcome: list[RecordCheck]
    expected: ExpectedDiff
    reference: list[ToolCall]
    fault: Fault | None = None
    """A tool failure injected while this variant runs, and when its traces are replayed."""

    @model_serializer(mode="wrap")
    def _omit_absent_fault(self, handler: SerializerFunctionWrapHandler) -> Any:
        # Task files without faults stay byte-identical to those written before faults existed.
        data = handler(self)
        if isinstance(data, dict) and data.get("fault") is None:
            data.pop("fault", None)
        return data


class Task(Spec):
    schema_version: Literal[1] = TASK_SCHEMA_VERSION
    id: str
    family: str
    split: Literal["dev", "main"]
    variants: list[Variant]

    @model_validator(mode="after")
    def _variants_well_formed(self) -> "Task":
        if not self.variants or self.variants[0].kind != "original":
            raise ValueError("the first variant must be the original")
        names = [v.name for v in self.variants]
        if len(set(names)) != len(names):
            raise ValueError(f"duplicate variant names in {self.id}: {names}")
        return self

    @property
    def original(self) -> Variant:
        return self.variants[0]

    def variant(self, name: str) -> Variant:
        for variant in self.variants:
            if variant.name == name:
                return variant
        raise KeyError(name)
