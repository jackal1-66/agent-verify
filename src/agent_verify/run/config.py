"""Run configuration, read from a TOML file and validated."""

import hashlib
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agent_verify.agent.backend import SamplingParams


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RunSection(Strict):
    name: str
    tasks_dir: Path
    output_dir: Path
    split: Literal["dev", "main", "all"]
    families: list[str] = Field(default_factory=list)
    """Empty means all families."""
    variants: list[str] = Field(default_factory=list)
    """Empty means all variants."""
    samples: int = Field(ge=1)
    seed: int = 0
    max_steps: int = Field(default=12, ge=1)
    max_retries: int = Field(default=2, ge=0)
    workers: int = Field(default=16, ge=1)


class ModelSection(Strict):
    backend: Literal["vllm", "fake"]
    name: str
    revision: str
    base_url: str = "http://localhost:8000/v1"
    timeout_s: float = Field(default=180.0, gt=0)
    fake_failure_rate: float = Field(default=0.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _fake_only_options(self) -> "ModelSection":
        if self.backend != "fake" and self.fake_failure_rate:
            raise ValueError("fake_failure_rate only applies to the fake backend")
        return self


class RunConfig(Strict):
    run: RunSection
    model: ModelSection
    sampling: SamplingParams = Field(default_factory=SamplingParams)

    def fingerprint(self) -> str:
        """Hash of every setting that affects results (not the number of workers)."""
        data = self.model_dump(mode="json")
        del data["run"]["workers"]
        del data["model"]["timeout_s"]
        return hashlib.sha256(repr(sorted(_flatten(data))).encode()).hexdigest()[:16]


def _flatten(data: object, prefix: str = "") -> list[tuple[str, str]]:
    if isinstance(data, dict):
        return [item for k, v in data.items() for item in _flatten(v, f"{prefix}{k}.")]
    return [(prefix, repr(data))]


def load_config(path: Path) -> RunConfig:
    with path.open("rb") as handle:
        return RunConfig.model_validate(tomllib.load(handle))
