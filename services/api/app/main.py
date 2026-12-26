"""FastAPI application entry point and Phase 1 health endpoints."""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from app.core.config import Settings, get_settings
from app.core.database import create_runtime_engine, create_session_factory

logger = logging.getLogger("mmm.api")
SessionFactory = sessionmaker[Session]
EngineFactory = Callable[[Settings], Engine | None]


def create_app(
    settings_provider: Callable[[], Settings] = get_settings,
    engine_factory: EngineFactory = create_runtime_engine,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = engine_factory(settings_provider())
        try:
            application.state.db_engine = engine
            application.state.session_factory = create_session_factory(engine)
            yield
        finally:
            if engine is not None:
                engine.dispose()

    application = FastAPI(
        title="Make My Marriage API",
        version="0.1.0",
        lifespan=lifespan,
    )

    @application.middleware("http")
    async def safe_unhandled_errors(
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        try:
            return await call_next(request)
        except Exception as exc:
            # Exception messages and tracebacks can contain credentials or request data.
            # Log only the type here; this middleware is the single request error logger.
            logger.error("Unhandled request error type=%s", type(exc).__name__)
            return JSONResponse(
                status_code=500,
                content={"detail": "Internal server error"},
            )

    @application.get("/health/live", tags=["health"])
    def health_live() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/health/ready", tags=["health"])
    def health_ready(request: Request) -> JSONResponse:
        factory: SessionFactory | None = request.app.state.session_factory
        if factory is None:
            return JSONResponse(status_code=503, content={"status": "not_ready"})
        try:
            with factory() as session:
                session.execute(text("SELECT 1"))
        except SQLAlchemyError:
            return JSONResponse(status_code=503, content={"status": "not_ready"})
        return JSONResponse(status_code=200, content={"status": "ready"})

    return application


app = create_app()
