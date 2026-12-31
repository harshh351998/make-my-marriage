"""Standard `/api/v1` response envelopes and request correlation ID utilities."""

import re
import uuid
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def resolve_request_id(header_value: str | None) -> str:
    """Accept a safe bounded correlation ID or generate a fresh UUIDv4."""
    if header_value is not None:
        candidate = header_value.strip()
        if _SAFE_REQUEST_ID_RE.match(candidate):
            return candidate
    return str(uuid.uuid4())


def get_request_id(request: Request) -> str:
    existing: object = getattr(request.state, "request_id", None)
    if isinstance(existing, str) and existing:
        return existing
    generated = str(uuid.uuid4())
    request.state.request_id = generated
    return generated


def success_response(
    *,
    data: Any,
    request_id: str,
    status_code: int = 200,
    meta: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    merged_meta: dict[str, Any] = {"request_id": request_id}
    if meta:
        merged_meta.update(meta)
    response_headers = {"X-Request-ID": request_id}
    if headers:
        response_headers.update(headers)
    return JSONResponse(
        status_code=status_code,
        content={"success": True, "data": data, "meta": merged_meta},
        headers=response_headers,
    )


def error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    request_id: str,
    details: list[dict[str, str]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    response_headers = {"X-Request-ID": request_id}
    if headers:
        response_headers.update(headers)
    return JSONResponse(
        status_code=status_code,
        content={
            "success": False,
            "error": {
                "code": code,
                "message": message,
                "details": details or [],
            },
            "meta": {"request_id": request_id},
        },
        headers=response_headers,
    )
