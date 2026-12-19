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
    backend: Literal["vllm", "api", "fake"]
    """`api`: a hosted OpenAI-compatible endpoint, whose address and key are read from the
    environment variables named by `base_url_env` and `api_key_env` (never from the config)."""
    name: str
    revision: str
    """The weights' revision; for `api`, a label of what was served, since it cannot be pinned."""
    base_url: str = "http://localhost:8000/v1"
    base_url_env: str | None = None
    api_key_env: str | None = None
    timeout_s: float = Field(default=180.0, gt=0)
    fake_failure_rate: float = Field(default=0.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _backend_options(self) -> "ModelSection":
        if self.backend != "fake" and self.fake_failure_rate:
            raise ValueError("fake_failure_rate only applies to the fake backend")
        access = (self.base_url_env, self.api_key_env)
        if (self.backend == "api" and None in access) or (
            self.backend != "api" and access != (None, None)
        ):
            raise ValueError(
                "base_url_env and api_key_env are required with backend 'api' and only then"
            )
        return self


class RunConfig(Strict):
    run: RunSection
    model: ModelSection
    sampling: SamplingParams = Field(default_factory=SamplingParams)

    def fingerprint(self) -> str:
        """Hash of every setting that affects results (not the number of workers)."""
        data = self.model_dump(mode="json")
        del data["run"]["workers"]
        drop_access_fields(data["model"])
        return hashlib.sha256(repr(sorted(_flatten(data))).encode()).hexdigest()[:16]


def drop_access_fields(model: dict[str, object]) -> None:
    """Remove settings that do not affect results from a dumped `ModelSection`. Where to reach
    the model is part of the result only as the endpoint itself, which `api` keeps out of files;
    unset fields are dropped so fingerprints from before they existed still match."""
    del model["timeout_s"]
    for key in ("base_url_env", "api_key_env"):
        if model[key] is None:
            del model[key]


def _flatten(data: object, prefix: str = "") -> list[tuple[str, str]]:
    if isinstance(data, dict):
        return [item for k, v in data.items() for item in _flatten(v, f"{prefix}{k}.")]
    return [(prefix, repr(data))]


def load_config(path: Path) -> RunConfig:
    with path.open("rb") as handle:
        return RunConfig.model_validate(tomllib.load(handle))
