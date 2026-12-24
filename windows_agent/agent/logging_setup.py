"""Structured JSON logging configuration for LaptopControl with secret redaction."""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from typing import Any

_SENSITIVE_URI_RE = re.compile(r"(mongodb(?:\+srv)?://)([^:@\s]+):([^@\s]+)@", re.IGNORECASE)


def _redact_secrets(text: str) -> str:
    """Redact credentials from MongoDB URIs or sensitive tokens before logging."""
    if not text:
        return text
    return _SENSITIVE_URI_RE.sub(r"\1***:***@", text)


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line structured JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": _redact_secrets(record.getMessage()),
        }
        extra_data = getattr(record, "extra_data", None)
        if isinstance(extra_data, dict):
            payload["data"] = extra_data
        if record.exc_info:
            payload["exc"] = _redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: int | str | None = None) -> None:
    """Configure root logger with structured JSON output to stdout."""
    root = logging.getLogger("laptopcontrol")
    if level is None:
        level = os.environ.get("LAPTOPCONTROL_LOG_LEVEL", "INFO").strip().upper() or "INFO"
    resolved_level = getattr(logging, str(level).upper(), logging.INFO) if isinstance(level, str) else level
    if root.handlers:
        root.setLevel(resolved_level)
        return
    root.setLevel(resolved_level)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.propagate = False


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced logger under laptopcontrol."""
    configure_logging()
    return logging.getLogger(f"laptopcontrol.{name}")
