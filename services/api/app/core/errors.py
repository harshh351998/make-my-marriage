"""Centralized application exception taxonomy and safe FastAPI handlers."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.envelope import error_response, get_request_id

_HTTP_CODE_MAP: dict[int, tuple[str, str]] = {
    400: ("VALIDATION_ERROR", "The request could not be processed."),
    401: ("AUTH_INVALID_CREDENTIALS", "Authentication is required."),
    403: ("PERMISSION_DENIED", "You do not have permission to perform this action."),
    404: ("RESOURCE_NOT_FOUND", "The requested resource was not found."),
    405: ("METHOD_NOT_ALLOWED", "HTTP method is not allowed for this endpoint."),
    409: ("CONFLICT", "The request conflicts with the current resource state."),
    413: ("PAYLOAD_TOO_LARGE", "Request body exceeds the allowed size limit."),
    429: ("RATE_LIMITED", "Too many requests. Please try again later."),
}

_SENSITIVE_FIELD_PARTS = (
    "password",
    "passwd",
    "token",
    "secret",
    "csrf",
    "cookie",
    "session",
    "authorization",
)


class AppError(Exception):
    """Typed domain/application error serialized into the standard error envelope."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        details: list[dict[str, str]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or []
        self.headers = headers


def _is_sensitive_field(field_path: str) -> bool:
    lowered = field_path.lower()
    return any(part in lowered for part in _SENSITIVE_FIELD_PARTS)


def _sanitize_validation_details(exc: RequestValidationError) -> list[dict[str, str]]:
    """Strip `input`/`ctx` and suppress custom messages on sensitive fields."""
    details: list[dict[str, str]] = []
    for err in exc.errors():
        loc_parts = [str(part) for part in err.get("loc", ()) if part != "body"]
        field = ".".join(loc_parts) or "request"
        if _is_sensitive_field(field):
            msg = "Invalid value."
        else:
            msg = str(err.get("msg", "Invalid value."))
        details.append({"field": field, "message": msg})
    return details


def register_exception_handlers(application: FastAPI) -> None:
    """Attach safe, non-leaking exception handlers to the FastAPI application."""

    @application.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            request_id=get_request_id(request),
            details=exc.details,
            headers=exc.headers,
        )

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        return error_response(
            status_code=422,
            code="VALIDATION_ERROR",
            message="One or more fields are invalid.",
            request_id=get_request_id(request),
            details=_sanitize_validation_details(exc),
        )

    @application.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        request_id = get_request_id(request)
        headers = dict(exc.headers) if exc.headers else {}
        headers.setdefault("X-Request-ID", request_id)
        code, default_msg = _HTTP_CODE_MAP.get(
            exc.status_code,
            ("INTERNAL_ERROR", "An unexpected error occurred."),
        )
        if request.url.path.startswith("/api/v1"):
            return error_response(
                status_code=exc.status_code,
                code=code,
                message=default_msg,
                request_id=request_id,
                headers=headers,
            )
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": default_msg},
            headers=headers,
        )
