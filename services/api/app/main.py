"""FastAPI application entry point, security middleware, and health endpoints."""

import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from app.core.auth_config import AuthSettings, get_auth_settings
from app.core.config import Settings, get_settings
from app.core.database import (
    create_auth_engine,
    create_runtime_engine,
    create_session_factory,
)
from app.core.email import AuthEmailSender, build_email_sender
from app.core.envelope import error_response, resolve_request_id
from app.core.errors import register_exception_handlers
from app.core.logging import configure_api_logger
from app.core.rate_limit import InMemoryRateLimiter
from app.core.security import OtpHmacService, PasswordService, build_otp_hmac_service
from app.modules.auth.router import router as auth_router

logger = configure_api_logger("mmm.api")
SessionFactory = sessionmaker[Session]
EngineFactory = Callable[[Settings], Engine | None]
AuthEngineFactory = Callable[[AuthSettings], Engine | None]
PasswordServiceFactory = Callable[[], PasswordService]
EmailSenderFactory = Callable[[Settings], AuthEmailSender]
OtpHmacServiceFactory = Callable[[Settings], OtpHmacService]


def _default_otp_hmac_factory(settings: Settings) -> OtpHmacService:
    configured = (
        settings.otp_hmac_key.get_secret_value() if settings.otp_hmac_key is not None else None
    )
    return build_otp_hmac_service(app_env=settings.app_env, configured_key=configured)


def _resolve_route_template(request: Request) -> str:
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    if isinstance(template, str) and template:
        return template
    return "<unmatched>"


def _resolve_single_request_id(request: Request) -> str:
    values = request.headers.getlist("x-request-id")
    if len(values) != 1:
        return resolve_request_id(None)
    return resolve_request_id(values[0])


def create_app(
    settings_provider: Callable[[], Settings] = get_settings,
    engine_factory: EngineFactory = create_runtime_engine,
    auth_settings_provider: Callable[[], AuthSettings] = get_auth_settings,
    auth_engine_factory: AuthEngineFactory = create_auth_engine,
    password_service_factory: PasswordServiceFactory = PasswordService,
    email_sender_factory: EmailSenderFactory = build_email_sender,
    otp_hmac_service_factory: OtpHmacServiceFactory = _default_otp_hmac_factory,
) -> FastAPI:
    configure_api_logger("mmm.api")

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        settings = settings_provider()
        email_sender = email_sender_factory(settings)
        password_service = password_service_factory()
        otp_hmac_service = otp_hmac_service_factory(settings)
        engine = engine_factory(settings)
        auth_engine: Engine | None = None
        try:
            auth_settings = auth_settings_provider()
            if auth_engine_factory is create_auth_engine:
                auth_engine = create_auth_engine(
                    auth_settings,
                    connect_timeout_seconds=settings.db_connect_timeout_seconds,
                    statement_timeout_ms=settings.db_statement_timeout_ms,
                    lock_timeout_ms=settings.db_lock_timeout_ms,
                )
            else:
                auth_engine = auth_engine_factory(auth_settings)
            application.state.settings = settings
            application.state.email_sender = email_sender
            application.state.password_service = password_service
            application.state.otp_hmac_service = otp_hmac_service
            application.state.rate_limiter = InMemoryRateLimiter()
            application.state.db_engine = engine
            application.state.session_factory = create_session_factory(engine)
            application.state.auth_db_engine = auth_engine
            application.state.auth_session_factory = create_session_factory(auth_engine)
            yield
        finally:
            try:
                if auth_engine is not None:
                    auth_engine.dispose()
            finally:
                if engine is not None:
                    engine.dispose()

    application = FastAPI(
        title="Make My Marriage API",
        version="0.1.0",
        lifespan=lifespan,
    )
    register_exception_handlers(application)
    application.include_router(auth_router)

    @application.middleware("http")
    async def request_context_and_safe_errors(
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        request_id = _resolve_single_request_id(request)
        request.state.request_id = request_id
        started = time.perf_counter()

        try:
            response = await call_next(request)
        except Exception as exc:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            # Exception messages and tracebacks can contain credentials or request data.
            # Log only the type here; this middleware is the single request error logger.
            logger.error(
                "Unhandled request error type=%s",
                type(exc).__name__,
                extra={
                    "event": "http_error",
                    "request_id": request_id,
                    "method": request.method,
                    "route": _resolve_route_template(request),
                    "status_code": 500,
                    "duration_ms": duration_ms,
                    "error_type": type(exc).__name__,
                },
            )
            if request.url.path.startswith("/api/v1"):
                err_resp = error_response(
                    status_code=500,
                    code="INTERNAL_ERROR",
                    message="Internal server error",
                    request_id=request_id,
                )
                if request.url.path == "/api/v1/auth" or request.url.path.startswith(
                    "/api/v1/auth/"
                ):
                    err_resp.headers["Cache-Control"] = "no-store"
                    err_resp.headers["Pragma"] = "no-cache"
                return err_resp
            return JSONResponse(
                status_code=500,
                content={"detail": "Internal server error"},
                headers={"X-Request-ID": request_id},
            )

        response.headers.setdefault("X-Request-ID", request_id)
        if request.url.path == "/api/v1/auth" or request.url.path.startswith("/api/v1/auth/"):
            # Sensitive authentication responses must never be stored in browser/shared caches.
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
        return response

    @application.get("/health/live", tags=["health"])
    def health_live() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/health/ready", tags=["health"])
    def health_ready(request: Request) -> JSONResponse:
        runtime_factory: SessionFactory | None = request.app.state.session_factory
        auth_factory: SessionFactory | None = request.app.state.auth_session_factory
        if runtime_factory is None or auth_factory is None:
            return JSONResponse(status_code=503, content={"status": "not_ready"})
        try:
            with runtime_factory() as session:
                session.execute(text("SELECT 1"))
            with auth_factory() as auth_session:
                auth_session.execute(text("SELECT 1"))
        except SQLAlchemyError:
            return JSONResponse(status_code=503, content={"status": "not_ready"})
        return JSONResponse(status_code=200, content={"status": "ready"})

    return application


app = create_app()
