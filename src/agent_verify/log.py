"""Structured logging: library code logs events with fields; the CLI picks the output format.

Usage: `logger.info("episode done", extra=fields(task="x", steps=3))`.
"""

import json
import logging
import sys
from typing import Any

_FIELDS = "fields"


def fields(**values: Any) -> dict[str, Any]:
    return {_FIELDS: values}


class _TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        extra = getattr(record, _FIELDS, None)
        if extra:
            text += " " + " ".join(f"{k}={v}" for k, v in extra.items())
        return text


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **getattr(record, _FIELDS, {}),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def setup_logging(level: str = "INFO", *, as_json: bool = False) -> None:
    handler = logging.StreamHandler(sys.stderr)
    formatter: logging.Formatter
    if as_json:
        formatter = _JsonFormatter()
    else:
        formatter = _TextFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    handler.setFormatter(formatter)
    root = logging.getLogger("agent_verify")
    root.handlers[:] = [handler]
    root.setLevel(level)
