"""Versioned task files: one JSONL file per family, a manifest with hashes, and a JSON Schema."""

import hashlib
import json
from collections import defaultdict
from pathlib import Path

from pydantic import BaseModel

from agent_verify.tasks.generate import GENERATOR_VERSION
from agent_verify.tasks.schema import TASK_SCHEMA_VERSION, Task


class Manifest(BaseModel):
    schema_version: int
    generator_version: int
    seed: int
    per_family: int
    families: list[str] | None = None
    """The families generated, if not all of them."""
    files: dict[str, str]
    """File name to SHA-256 of its contents."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_tasks(
    directory: Path,
    tasks: list[Task],
    *,
    seed: int,
    per_family: int,
    generator_version: int = GENERATOR_VERSION,
    families: list[str] | None = None,
) -> Manifest:
    directory.mkdir(parents=True, exist_ok=True)
    by_family: dict[str, list[Task]] = defaultdict(list)
    for task in tasks:
        by_family[task.family].append(task)
    files = {}
    for family, family_tasks in by_family.items():
        path = directory / f"{family}.jsonl"
        path.write_text("".join(t.model_dump_json() + "\n" for t in family_tasks))
        files[path.name] = _sha256(path)
    manifest = Manifest(
        schema_version=TASK_SCHEMA_VERSION,
        generator_version=generator_version,
        seed=seed,
        per_family=per_family,
        families=families,
        files=files,
    )
    # Without `families` when all were generated, so older manifests are reproduced exactly.
    (directory / "manifest.json").write_text(
        manifest.model_dump_json(indent=2, exclude_none=True) + "\n"
    )
    schema = Task.model_json_schema()
    (directory / "schema.json").write_text(json.dumps(schema, indent=2) + "\n")
    return manifest


def load_tasks(directory: Path) -> list[Task]:
    """Load and validate every task, refusing files whose hash differs from the manifest."""
    manifest = Manifest.model_validate_json((directory / "manifest.json").read_text())
    if manifest.schema_version != TASK_SCHEMA_VERSION:
        raise ValueError(
            f"{directory} has task schema {manifest.schema_version}, "
            f"this version reads {TASK_SCHEMA_VERSION}"
        )
    tasks = []
    for name, digest in sorted(manifest.files.items()):
        path = directory / name
        if _sha256(path) != digest:
            raise ValueError(f"{path} does not match the hash in manifest.json")
        with path.open() as lines:
            for number, line in enumerate(lines, start=1):
                try:
                    tasks.append(Task.model_validate_json(line))
                except ValueError as exc:
                    raise ValueError(f"{path}:{number}: invalid task: {exc}") from exc
    return tasks
