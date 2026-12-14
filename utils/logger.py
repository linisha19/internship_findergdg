"""Structured logging with automatic secret redaction."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SECRET_PATTERNS = [
    re.compile(r"sk-tinyfish-[A-Za-z0-9_\-]+"),
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"sk-[A-Za-z0-9\-_]{16,}"),
    re.compile(r"(?i)(api[_-]?key|authorization|x-api-key|bearer)\s*[:=]\s*['\"]?([A-Za-z0-9\-_\.]{8,})['\"]?"),
]


def redact_secrets(text: str) -> str:
    """Mask API keys and bearer tokens before logging or displaying error messages."""
    if not text:
        return text
    sanitized = str(text)
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 2:
            sanitized = pattern.sub(lambda m: f"{m.group(1)}=[REDACTED]", sanitized)
        else:
            sanitized = pattern.sub("[REDACTED_KEY]", sanitized)

    for env_var in ("TINYFISH_API_KEY", "LLM_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "EMAIL_API_KEY", "SMTP_PASSWORD"):
        val = os.getenv(env_var, "").strip()
        if not val:
            try:
                import streamlit as st

                if hasattr(st, "secrets"):
                    s_val = st.secrets.get(env_var, "")
                    val = str(s_val).strip() if s_val else ""
            except Exception:
                val = ""
        if val and len(val) > 6 and val in sanitized:
            sanitized = sanitized.replace(val, "[REDACTED_KEY]")
    return sanitized


class RedactingJsonFormatter(logging.Formatter):
    """JSON structured log formatter that strips credentials and sensitive tokens."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
        }
        if hasattr(record, "extra_data") and isinstance(record.extra_data, dict):
            payload["data"] = {
                k: redact_secrets(str(v)) if isinstance(v, str) else v
                for k, v in record.extra_data.items()
            }
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def get_logger(name: str, level: str | None = None) -> logging.Logger:
    """Create or return a configured structured logger."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    resolved_level = (level or os.getenv("LOG_LEVEL", "INFO")).upper()
    logger.setLevel(getattr(logging, resolved_level, logging.INFO))
    logger.propagate = False

    formatter = RedactingJsonFormatter()
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    log_dir = Path(__file__).resolve().parent.parent / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_dir / "app.log", encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        # Never fail if file logging is restricted in read-only test environments.
        pass

    return logger
