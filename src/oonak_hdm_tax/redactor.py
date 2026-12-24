"""Recursive secret redaction for HDM.TAX logs, responses, and errors."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

REDACTED_PLACEHOLDER = "[REDACTED]"

_SECRET_KEYS: frozenset[str] = frozenset(
    {
        "x-api-token",
        "api_token",
        "token",
        "tokens",
        "authorization",
        "password",
        "cert_password",
        "secret",
    }
)

_HEADER_SECRET_RE = re.compile(
    r"(X-Api-Token|Authorization)\s*[:=]\s*(?:(?:Bearer|Basic|Token|ApiKey)\s+)?([^\s,;\"']+)",
    re.IGNORECASE,
)


def redact_string(text: str, secrets: Iterable[str] = ()) -> str:
    """Mask known API tokens and auth headers inside a string."""
    result = text
    for secret in secrets:
        trimmed = secret.strip()
        if trimmed:
            result = result.replace(trimmed, REDACTED_PLACEHOLDER)
    return _HEADER_SECRET_RE.sub(rf"\1: {REDACTED_PLACEHOLDER}", result)


def redact_value(value: Any, secrets: Iterable[str] = ()) -> Any:
    """Recursively mask secret values inside strings, lists, tuples, and dicts."""
    secret_tuple = tuple(secrets)
    if isinstance(value, str):
        return redact_string(value, secret_tuple)
    if isinstance(value, list):
        return [redact_value(item, secret_tuple) for item in value]
    if isinstance(value, tuple):
        return [redact_value(item, secret_tuple) for item in value]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, val in value.items():
            key_str = str(key)
            if key_str.strip().lower() in _SECRET_KEYS:
                out[key_str] = REDACTED_PLACEHOLDER
            else:
                out[key_str] = redact_value(val, secret_tuple)
        return out
    return value


def redact_dict(data: dict[str, Any], secrets: Iterable[str] = ()) -> dict[str, Any]:
    """Return a deep copy of `data` with sensitive keys and secret tokens redacted."""
    redacted = redact_value(data, secrets)
    return redacted if isinstance(redacted, dict) else {}
