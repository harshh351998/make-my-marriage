"""Structured, redacted JSON logging utilities.

Zero raw tokens, cookies, SHA-256 digests, passwords, Authorization headers,
or token-bearing query strings may ever be emitted through this logger.
"""

import json
import logging
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

REDACTED = "[REDACTED]"
_REDACTING_HANDLER_ATTR = "_mmm_redacting_handler"

_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "app_password",
    "smtp_password",
    "secret",
    "token",
    "cookie",
    "csrf",
    "authorization",
    "digest",
    "hash",
    "api_key",
    "api-key",
    "apikey",
    "brevo_api_key",
    "otp",
    "hmac_key",
    "recipient",
    "text_body",
    "html_body",
    "message_body",
    "provider_response",
    "response_body",
)

# Order matters: full-header rules run before narrower key=value rules.
_SENSITIVE_VALUE_PATTERNS = (
    re.compile(r"(?i)(\bauthorization\s*:\s*)[^\r\n]+"),
    re.compile(r"(?i)(\bapi-key\s*:\s*)[^\r\n]+"),
    re.compile(r"(?i)(\bset-cookie\s*:\s*)[^\r\n]+"),
    re.compile(r"(?i)(\bcookie\s*:\s*)[^\r\n]+"),
    re.compile(r"(?i)(\bbearer\s+)\S+"),
    re.compile(r"(?i)(\bbasic\s+)\S+"),
    re.compile(r"\bx(?:key|smtp)sib-[A-Za-z0-9._-]+"),
    re.compile(r"(?i)([a-z][a-z0-9+.-]*://[^:\s/]+:)[^@\s/]+(@)"),
    re.compile(
        r"(?i)([?&](?:token|password|passwd|secret|csrf|session|code|otp|otp_code|digest|api_key)=)[^&\s#\"']+"
    ),
    re.compile(r"(?i)(\b(?:__Host-)?mmm_(?:session|csrf)\s*=\s*)[^;\s,\"']+"),
    re.compile(
        r"(?i)(\b(?:password|passwd|app_password|smtp_password|secret|token|csrf|digest|api_key|api-key|brevo_api_key|session_token|otp|otp_code|hmac_key)\s*[:=]\s*)[^;\s,\"'&]+"
    ),
)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_KEY_PARTS)


def redact_string(value: str) -> str:
    redacted = value
    for pattern in _SENSITIVE_VALUE_PATTERNS:
        if pattern.groups == 2:
            redacted = pattern.sub(rf"\1{REDACTED}\2", redacted)
        elif pattern.groups == 1:
            redacted = pattern.sub(rf"\1{REDACTED}", redacted)
        else:
            redacted = pattern.sub(REDACTED, redacted)
    return redacted


def redact_value(value: Any) -> Any:
    """Recursively redact mappings, lists, tuples, sets, and strings."""
    if isinstance(value, Mapping):
        return redact_mapping(value)
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, tuple):
        return [redact_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [redact_value(item) for item in value]
    if isinstance(value, str):
        return redact_string(value)
    return value


def redact_mapping(data: Mapping[Any, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for raw_key, value in data.items():
        key = str(raw_key)
        if _is_sensitive_key(key):
            cleaned[key] = REDACTED
        else:
            cleaned[key] = redact_value(value)
    return cleaned


class RedactingJsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with sensitive fields redacted."""

    _EXTRA_FIELDS = (
        "event",
        "request_id",
        "method",
        "route",
        "status_code",
        "duration_ms",
        "error_type",
        "details",
    )

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_string(record.getMessage()),
        }
        for field in self._EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info and record.exc_info[0] is not None:
            payload["error_type"] = record.exc_info[0].__name__
        return json.dumps(redact_mapping(payload), separators=(",", ":"), default=str)


def configure_api_logger(name: str = "mmm.api") -> logging.Logger:
    """Attach a single RedactingJsonFormatter handler idempotently.

    Preserves existing handlers and propagation (so test `caplog` hooks continue
    to capture records) without duplicating handlers across `create_app()` calls.
    """
    logger = logging.getLogger(name)
    has_redacting_handler = any(
        getattr(handler, _REDACTING_HANDLER_ATTR, False) for handler in logger.handlers
    )
    if not has_redacting_handler:
        handler = logging.StreamHandler()
        handler.setFormatter(RedactingJsonFormatter())
        setattr(handler, _REDACTING_HANDLER_ATTR, True)
        logger.addHandler(handler)
    return logger


def get_api_logger(name: str = "mmm.api") -> logging.Logger:
    return logging.getLogger(name)
