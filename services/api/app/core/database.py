"""Synchronous SQLAlchemy runtime engine and request-scoped sessions."""

from collections.abc import Generator

from fastapi import Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings

SessionFactory = sessionmaker[Session]


def create_runtime_engine(settings: Settings) -> Engine | None:
    """Create an engine using runtime settings only; never migration credentials."""
    url = settings.database_url
    if url is None:
        return None
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)


def create_session_factory(engine: Engine | None) -> SessionFactory | None:
    if engine is None:
        return None
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db_session(request: Request) -> Generator[Session, None, None]:
    """Yield a request session and close it even when request handling fails."""
    factory: SessionFactory | None = request.app.state.session_factory
    if factory is None:
        raise RuntimeError("Runtime database is not configured")
    with factory() as session:
        yield session
