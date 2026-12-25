"""Recursive secret redaction for HDM.TAX logs, responses, and errors."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

REDACTED_PLACEHOLDER = "[REDACTED]"

_SECRET_KEYS: frozenset[str] = frozenset(
    {
        "x-api-token",
        "x-api-key",
        "api_token",
        "api_key",
        "apikey",
        "token",
        "tokens",
        "access_token",
        "refresh_token",
        "authorization",
        "password",
        "cert_password",
        "secret",
        "client_secret",
        "private_key",
        "cookie",
        "set-cookie",
    }
)

_URL_USERINFO_RE = re.compile(r"(https?://)([^/\s@]+)@", re.IGNORECASE)
_HEADER_SECRET_RE = re.compile(
    r"(X-Api-Token|X-Api-Key|Authorization)\s*[:=]\s*(?:(?:Bearer|Basic|Token|ApiKey)\s+)?([^\s,;\"'&]+)",
    re.IGNORECASE,
)
_STANDALONE_AUTH_RE = re.compile(r"\b(Bearer|Basic)\s+([^\s,;\"'&]+)", re.IGNORECASE)
_QUERY_SECRET_RE = re.compile(
    r"(^|[?&\s;,])(token|password|passwd|api_key|apikey|api_token|access_token|refresh_token|client_secret|secret|private_key)=([^&#\s,\"';]+)",
    re.IGNORECASE,
)


def redact_string(text: str, secrets: Iterable[str] = ()) -> str:
    """Mask known API tokens, URL userinfo, auth headers, and secret query params."""
    result = text
    for secret in secrets:
        if secret:
            result = result.replace(secret, REDACTED_PLACEHOLDER)
        trimmed = secret.strip()
        if trimmed and trimmed != secret:
            result = result.replace(trimmed, REDACTED_PLACEHOLDER)
    result = _URL_USERINFO_RE.sub(rf"\1{REDACTED_PLACEHOLDER}@", result)
    result = _HEADER_SECRET_RE.sub(rf"\1: {REDACTED_PLACEHOLDER}", result)
    result = _STANDALONE_AUTH_RE.sub(rf"\1 {REDACTED_PLACEHOLDER}", result)
    return _QUERY_SECRET_RE.sub(rf"\1\2={REDACTED_PLACEHOLDER}", result)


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
