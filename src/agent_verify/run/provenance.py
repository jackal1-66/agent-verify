"""Where a result came from: code version and task-set identity."""

import hashlib
import subprocess
from importlib.metadata import version
from pathlib import Path


def code_version() -> str:
    """Git commit of the working tree (with `-dirty` if modified), else the package version."""
    root = Path(__file__).resolve().parent
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return f"agent-verify {version('agent-verify')}"
    return commit + ("-dirty" if status.strip() else "")


def task_set_id(tasks_dir: Path) -> str:
    """Hash of the task manifest, which itself pins the hash of every task file."""
    return hashlib.sha256((tasks_dir / "manifest.json").read_bytes()).hexdigest()[:16]
