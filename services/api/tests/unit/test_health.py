import logging

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from httpx2 import Response
from pytest import LogCaptureFixture
from sqlalchemy.exc import SQLAlchemyError

from app.core.auth_config import AuthSettings
from app.core.config import Settings
from app.core.database import get_auth_db_session, get_db_session
from app.main import create_app


class SessionDouble:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.closed = False

    def __enter__(self) -> "SessionDouble":
        return self

    def __exit__(self, *_: object) -> None:
        self.closed = True

    def execute(self, _statement: object) -> None:
        if self.fail:
            raise SQLAlchemyError("connection password=must-not-be-returned")


def unavailable_settings() -> Settings:
    return Settings(_env_file=None, db_password=None)


def unavailable_auth_settings() -> AuthSettings:
    return AuthSettings(_env_file=None, db_password=None)


def configured_settings() -> Settings:
    return Settings(_env_file=None, db_user="mmm_app", db_password="test-only-password")


def configured_auth_settings() -> AuthSettings:
    return AuthSettings(_env_file=None, db_user="mmm_auth_app", db_password="test-auth-password")


def assert_generic_unavailable(response: Response) -> None:
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}
    body = response.text.lower()
    assert "password" not in body
    assert "postgresql" not in body
    assert "test-only-password" not in body
    assert "test-auth-password" not in body


def test_liveness_succeeds_without_database() -> None:
    app = create_app(
        settings_provider=unavailable_settings,
        auth_settings_provider=unavailable_auth_settings,
    )
    with TestClient(app) as client:
        response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_is_unavailable_when_runtime_configuration_is_missing() -> None:
    app = create_app(
        settings_provider=unavailable_settings,
        auth_settings_provider=unavailable_auth_settings,
    )
    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert_generic_unavailable(response)


def test_readiness_is_unavailable_when_auth_pool_is_missing() -> None:
    app = create_app(
        settings_provider=configured_settings,
        auth_settings_provider=unavailable_auth_settings,
    )
    runtime_session = SessionDouble()
    with TestClient(app) as client:
        app.state.session_factory = lambda: runtime_session
        app.state.auth_session_factory = None
        response = client.get("/health/ready")

    assert_generic_unavailable(response)


def test_readiness_is_unavailable_when_runtime_connection_fails() -> None:
    app = create_app(
        settings_provider=configured_settings,
        auth_settings_provider=configured_auth_settings,
    )
    runtime_session = SessionDouble(fail=True)
    auth_session = SessionDouble()
    with TestClient(app) as client:
        app.state.session_factory = lambda: runtime_session
        app.state.auth_session_factory = lambda: auth_session
        response = client.get("/health/ready")

    assert_generic_unavailable(response)
    assert runtime_session.closed


def test_readiness_is_unavailable_when_auth_connection_fails() -> None:
    app = create_app(
        settings_provider=configured_settings,
        auth_settings_provider=configured_auth_settings,
    )
    runtime_session = SessionDouble()
    auth_session = SessionDouble(fail=True)
    with TestClient(app) as client:
        app.state.session_factory = lambda: runtime_session
        app.state.auth_session_factory = lambda: auth_session
        response = client.get("/health/ready")

    assert_generic_unavailable(response)
    assert runtime_session.closed
    assert auth_session.closed


def test_readiness_succeeds_when_both_pools_succeed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MMM_MIGRATION_DB_HOST", raising=False)
    monkeypatch.delenv("MMM_MIGRATION_DB_PORT", raising=False)
    monkeypatch.delenv("MMM_MIGRATION_DB_NAME", raising=False)
    monkeypatch.delenv("MMM_MIGRATION_DB_USER", raising=False)
    monkeypatch.delenv("MMM_MIGRATION_DB_PASSWORD", raising=False)
    app = create_app(
        settings_provider=configured_settings,
        auth_settings_provider=configured_auth_settings,
    )
    runtime_session = SessionDouble()
    auth_session = SessionDouble()
    with TestClient(app) as client:
        app.state.session_factory = lambda: runtime_session
        app.state.auth_session_factory = lambda: auth_session
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
    assert runtime_session.closed
    assert auth_session.closed


def test_unhandled_errors_are_generic_logged_once_and_close_both_sessions(
    caplog: LogCaptureFixture,
) -> None:
    app = create_app(
        settings_provider=unavailable_settings,
        auth_settings_provider=unavailable_auth_settings,
    )
    runtime_session = SessionDouble()
    auth_session = SessionDouble()

    def explode(
        _session: object = Depends(get_db_session),
        _auth_session: object = Depends(get_auth_db_session),
    ) -> None:
        raise ValueError(
            "password=do-not-log; postgresql://user:do-not-log@localhost/db; "
            "Bearer token-do-not-log; Cookie: cookie-do-not-log"
        )

    app.add_api_route("/explode", explode, methods=["GET"])
    with TestClient(app, raise_server_exceptions=False) as client:
        app.state.session_factory = lambda: runtime_session
        app.state.auth_session_factory = lambda: auth_session
        with caplog.at_level(logging.ERROR, logger="mmm.api"):
            response = client.get(
                "/explode",
                headers={"Authorization": "Bearer header-token", "Cookie": "session=cookie"},
            )

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert runtime_session.closed
    assert auth_session.closed
    matching = [record for record in caplog.records if record.name == "mmm.api"]
    assert len(matching) == 1
    assert "ValueError" in matching[0].message
    output = " ".join(record.message for record in matching).lower()
    for sensitive in ("do-not-log", "header-token", "cookie", "password=", "postgresql://"):
        assert sensitive not in output
