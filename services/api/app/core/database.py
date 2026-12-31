"""Synchronous SQLAlchemy engines and request-scoped sessions.

Business runtime (mmm_app) and authentication runtime (mmm_auth_app) use
separate Engine instances and connection pools. Separate pools enforce
database credential separation only — not OS process isolation (UDR-003).
"""

from collections.abc import Generator

from fastapi import Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.auth_config import AuthSettings
from app.core.config import Settings

SessionFactory = sessionmaker[Session]

DEFAULT_CONNECT_TIMEOUT_SECONDS = 5
DEFAULT_STATEMENT_TIMEOUT_MS = 10_000
DEFAULT_LOCK_TIMEOUT_MS = 3_000


def _build_pg_connect_args(
    *,
    application_name: str,
    connect_timeout_seconds: int = DEFAULT_CONNECT_TIMEOUT_SECONDS,
    statement_timeout_ms: int = DEFAULT_STATEMENT_TIMEOUT_MS,
    lock_timeout_ms: int = DEFAULT_LOCK_TIMEOUT_MS,
) -> dict[str, str | int]:
    return {
        "application_name": application_name,
        "connect_timeout": connect_timeout_seconds,
        "options": (
            f"-c statement_timeout={statement_timeout_ms} -c lock_timeout={lock_timeout_ms}"
        ),
    }


def create_runtime_engine(settings: Settings) -> Engine | None:
    """Create the business runtime engine (mmm_app only; never auth or migration)."""
    url = settings.database_url
    if url is None:
        return None
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        connect_args=_build_pg_connect_args(
            application_name="mmm_app",
            connect_timeout_seconds=settings.db_connect_timeout_seconds,
            statement_timeout_ms=settings.db_statement_timeout_ms,
            lock_timeout_ms=settings.db_lock_timeout_ms,
        ),
    )


def create_auth_engine(
    settings: AuthSettings,
    *,
    connect_timeout_seconds: int = DEFAULT_CONNECT_TIMEOUT_SECONDS,
    statement_timeout_ms: int = DEFAULT_STATEMENT_TIMEOUT_MS,
    lock_timeout_ms: int = DEFAULT_LOCK_TIMEOUT_MS,
) -> Engine | None:
    """Create the authentication runtime engine (mmm_auth_app only)."""
    url = settings.database_url
    if url is None:
        return None
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        connect_args=_build_pg_connect_args(
            application_name="mmm_auth_app",
            connect_timeout_seconds=connect_timeout_seconds,
            statement_timeout_ms=statement_timeout_ms,
            lock_timeout_ms=lock_timeout_ms,
        ),
    )


def create_session_factory(engine: Engine | None) -> SessionFactory | None:
    if engine is None:
        return None
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db_session(request: Request) -> Generator[Session, None, None]:
    """Yield a business runtime session and close it even on request failure."""
    factory: SessionFactory | None = request.app.state.session_factory
    if factory is None:
        raise RuntimeError("Runtime database is not configured")
    with factory() as session:
        yield session


def get_auth_db_session(request: Request) -> Generator[Session, None, None]:
    """Yield an authentication runtime session and close it even on request failure."""
    factory: SessionFactory | None = request.app.state.auth_session_factory
    if factory is None:
        raise RuntimeError("Authentication database is not configured")
    with factory() as session:
        yield session
