"""Origin validation and double-submit CSRF verification helpers."""

from urllib.parse import urlsplit

from fastapi import Request

from app.core.errors import AppError
from app.core.security import constant_time_equals


def _extract_origin_from_referer(referer: str) -> str | None:
    try:
        parsed = urlsplit(referer.strip())
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}".lower()


def verify_origin(request: Request, *, allowed_origin: str) -> None:
    """Require `Origin` (or `Referer` fallback) to match normalized `allowed_origin`."""
    expected = allowed_origin.strip().rstrip("/").lower()
    origin_header = request.headers.get("origin")
    candidate: str | None

    if origin_header is not None:
        candidate = origin_header.strip().rstrip("/").lower()
    else:
        referer = request.headers.get("referer")
        candidate = _extract_origin_from_referer(referer) if referer else None

    if not candidate or not constant_time_equals(candidate, expected):
        raise AppError(
            status_code=403,
            code="CSRF_VALIDATION_FAILED",
            message="Request origin validation failed.",
        )


def verify_csrf_double_submit(
    request: Request,
    *,
    allowed_origin: str,
    csrf_cookie_name: str,
) -> None:
    """Validate Origin AND constant-time double-submit `X-CSRF-Token` == cookie."""
    verify_origin(request, allowed_origin=allowed_origin)
    cookie_token = request.cookies.get(csrf_cookie_name, "").strip()
    header_token = request.headers.get("x-csrf-token", "").strip()
    if not cookie_token or not header_token or not constant_time_equals(cookie_token, header_token):
        raise AppError(
            status_code=403,
            code="CSRF_VALIDATION_FAILED",
            message="CSRF token validation failed.",
        )
