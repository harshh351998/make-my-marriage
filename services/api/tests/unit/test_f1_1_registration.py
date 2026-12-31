"""API & security tests for F1.1 registration, email verification, and resend."""

import hashlib
import logging
import secrets
from typing import Any

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from psycopg import ProgrammingError
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.core.auth_config import AuthSettings
from app.core.config import Settings
from app.core.database import get_auth_db_session
from app.core.email import InMemoryEmailSink
from app.core.security import PasswordService, decode_and_hash_opaque_token, generate_opaque_token
from app.main import create_app
from app.modules.auth.service import GENERIC_VERIFICATION_MESSAGE

ORIGIN_HDR = {"Origin": "http://localhost:3000"}


def _synthetic_passphrase() -> str:
    return f"Synthetic-{secrets.token_hex(8)}!Aa1"


def _synthetic_short_passphrase() -> str:
    # Strictly < 12 chars to exercise minimum-length validation and non-echoing.
    return f"s{secrets.token_hex(3)}!"


class _FakeResult:
    def __init__(self, scalar_val: Any = None, row_val: Any = None) -> None:
        self._scalar = scalar_val
        self._row = row_val

    def scalar_one_or_none(self) -> Any:
        return self._scalar

    def scalar_one(self) -> Any:
        return self._scalar

    def one_or_none(self) -> Any:
        return self._row


class _FakeAuthSession:
    def __init__(
        self,
        *,
        scalar_val: Any = None,
        row_val: Any = None,
        exc: Exception | None = None,
    ) -> None:
        self.scalar_val = scalar_val
        self.row_val = row_val
        self.exc = exc
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def execute(self, stmt: Any, params: dict[str, Any]) -> _FakeResult:
        self.calls.append((str(stmt), dict(params)))
        if self.exc is not None:
            raise self.exc
        return _FakeResult(scalar_val=self.scalar_val, row_val=self.row_val)

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True

    def close(self) -> None:
        self.closed = True


def _build_test_app(
    session_double: _FakeAuthSession,
    email_sink: InMemoryEmailSink,
    *,
    register_max: int = 10,
    challenge_max: int = 3,
) -> TestClient:
    settings = Settings(
        _env_file=None,
        app_env="test",
        web_origin="http://localhost:3000",
        register_rate_limit_max=register_max,
        challenge_rate_limit_max=challenge_max,
    )
    fast_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    app = create_app(
        settings_provider=lambda: settings,
        auth_settings_provider=lambda: AuthSettings(_env_file=None, db_password=None),
        password_service_factory=lambda: PasswordService(hasher=fast_hasher),
        email_sender_factory=lambda _s: email_sink,
    )

    def override_auth_session():  # type: ignore[no-untyped-def]
        yield session_double

    app.dependency_overrides[get_auth_db_session] = override_auth_session
    return TestClient(app, raise_server_exceptions=False)


def test_register_new_user_hashes_password_stores_digest_and_sends_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session = _FakeAuthSession(scalar_val=True)
    sink = InMemoryEmailSink()
    secret_pw = "MyStrongPassphrase!2026"

    with _build_test_app(session, sink) as client:
        with caplog.at_level(logging.DEBUG, logger="mmm.api"):
            res = client.post(
                "/api/v1/auth/register",
                json={
                    "display_name": "  Aarav Mehta ",
                    "email": "  Aarav@Example.COM ",
                    "password": secret_pw,
                },
                headers={**ORIGIN_HDR, "X-Request-ID": "reg_ok_0001"},
            )

    assert res.status_code == 202
    assert res.json() == {
        "success": True,
        "data": {"message": GENERIC_VERIFICATION_MESSAGE},
        "meta": {"request_id": "reg_ok_0001"},
    }
    assert session.committed is True
    assert session.rolled_back is False
    assert len(session.calls) == 1
    sql, params = session.calls[0]
    assert "mmm.register_pending_user_with_link_and_otp" in sql
    assert params["display_name"] == "Aarav Mehta"
    assert params["normalized_email"] == "aarav@example.com"
    assert params["password_hash"].startswith("$argon2id$")
    assert secret_pw not in params["password_hash"]
    assert isinstance(params["link_digest"], bytes) and len(params["link_digest"]) == 32
    assert isinstance(params["otp_digest"], bytes) and len(params["otp_digest"]) == 32

    assert len(sink.messages) == 1
    sent_token = sink.messages[0].raw_token
    sent_otp = sink.messages[0].raw_otp
    assert sent_otp is not None and len(sent_otp) == 6 and sent_otp.isdigit()
    assert decode_and_hash_opaque_token(sent_token) == params["link_digest"]
    assert sent_token not in res.text
    assert sent_otp not in res.text
    assert secret_pw not in res.text
    assert secret_pw not in caplog.text
    assert sent_token not in caplog.text
    assert sent_otp not in caplog.text


def test_register_duplicate_returns_identical_202_and_sends_zero_emails() -> None:
    session = _FakeAuthSession(scalar_val=False)
    sink = InMemoryEmailSink()

    with _build_test_app(session, sink) as client:
        res = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "Duplicate User",
                "email": "aarav@example.com",
                "password": _synthetic_passphrase(),
            },
            headers=ORIGIN_HDR,
        )

    assert res.status_code == 202
    assert res.json()["data"] == {"message": GENERIC_VERIFICATION_MESSAGE}
    assert session.committed is True
    assert len(sink.messages) == 0


def test_register_validation_errors_origin_and_rate_limit() -> None:
    session = _FakeAuthSession(scalar_val=True)
    sink = InMemoryEmailSink()

    with _build_test_app(session, sink, register_max=2) as client:
        # Short password (< 12 chars) -> 422, password NOT echoed
        short_pw = _synthetic_short_passphrase()
        r_tiny = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "Aarav",
                "email": "a@example.com",
                "password": short_pw,
            },
            headers=ORIGIN_HDR,
        )
        assert r_tiny.status_code == 422
        assert short_pw not in r_tiny.text
        assert r_tiny.json()["error"]["code"] == "VALIDATION_ERROR"

        # Invalid origin -> 403 CSRF_VALIDATION_FAILED
        r_origin = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "Aarav",
                "email": "a@example.com",
                "password": _synthetic_passphrase(),
            },
            headers={"Origin": "https://evil.example"},
        )
        assert r_origin.status_code == 403
        assert r_origin.json()["error"]["code"] == "CSRF_VALIDATION_FAILED"

        # Rate limit (max=2 per IP): r_tiny was #1, r_ok1 is #2 (allowed), r_429 is #3 (blocked)
        r_ok1 = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "Aarav",
                "email": "a@example.com",
                "password": _synthetic_passphrase(),
            },
            headers=ORIGIN_HDR,
        )
        assert r_ok1.status_code == 202
        r_429 = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "Aarav",
                "email": "b@example.com",
                "password": _synthetic_passphrase(),
            },
            headers=ORIGIN_HDR,
        )
        assert r_429.status_code == 429
        assert r_429.json()["error"]["code"] == "RATE_LIMITED"
        assert int(r_429.headers["retry-after"]) >= 1


def test_register_sink_failure_keeps_generic_202() -> None:
    class _FailingSink(InMemoryEmailSink):
        def send_verification_email(
            self,
            *,
            recipient: str,
            raw_token: str,
            raw_otp: str | None = None,
        ) -> None:
            raise RuntimeError(f"smtp failed token={raw_token}")

    session = _FakeAuthSession(scalar_val=True)
    with _build_test_app(session, _FailingSink()) as client:
        res = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "Aarav",
                "email": "aarav@example.com",
                "password": _synthetic_passphrase(),
            },
            headers=ORIGIN_HDR,
        )
    assert res.status_code == 202
    assert session.committed is True
    assert "smtp failed" not in res.text


def test_resend_verification_respects_should_send_cooldown_and_rate_limit() -> None:
    from uuid import uuid4

    # First call: lock returns user_id and bundle returns True -> 1 email
    uid = uuid4()

    class _ResendSession(_FakeAuthSession):
        def __init__(self) -> None:
            super().__init__()
            self.can_issue = True

        def execute(self, stmt: Any, params: dict[str, Any]) -> _FakeResult:
            sql = str(stmt)
            self.calls.append((sql, dict(params)))
            if "lock_pending_user_for_resend" in sql:
                return _FakeResult(scalar_val=uid if self.can_issue else None)
            if "issue_email_verification_bundle" in sql:
                return _FakeResult(scalar_val=self.can_issue)
            raise AssertionError(sql)

    s_true = _ResendSession()
    sink = InMemoryEmailSink()
    with _build_test_app(s_true, sink, challenge_max=2) as client:
        r1 = client.post(
            "/api/v1/auth/email/resend",
            json={"email": "Aarav@Example.COM"},
            headers=ORIGIN_HDR,
        )
        assert r1.status_code == 202
        assert len(sink.messages) == 1
        assert sink.messages[0].raw_otp is not None and len(sink.messages[0].raw_otp) == 6

        # Second call: DB cooldown returns no user_id -> 0 extra emails, identical 202
        s_true.can_issue = False
        r2 = client.post(
            "/api/v1/auth/email/resend",
            json={"email": "aarav@example.com"},
            headers=ORIGIN_HDR,
        )
        assert r2.status_code == 202
        assert r2.json()["data"] == r1.json()["data"]
        assert len(sink.messages) == 1

        # Third call hits API rate limit -> 429
        r3 = client.post(
            "/api/v1/auth/email/resend",
            json={"email": "aarav@example.com"},
            headers=ORIGIN_HDR,
        )
        assert r3.status_code == 429
        assert r3.json()["error"]["code"] == "RATE_LIMITED"


def test_verify_email_happy_path_malformed_and_db_rejection() -> None:
    raw_token, expected_digest = generate_opaque_token()
    session = _FakeAuthSession(row_val=("ACTIVE", "2026-12-29T12:00:00Z"))
    sink = InMemoryEmailSink()

    with _build_test_app(session, sink) as client:
        r_ok = client.post(
            "/api/v1/auth/email/verify",
            json={"token": raw_token},
            headers=ORIGIN_HDR,
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["data"] == {"account_status": "ACTIVE", "email_verified": True}
        assert session.calls[0][1]["token_digest"] == expected_digest
        assert hashlib.sha256(b"x").digest() != expected_digest
        assert session.committed is True

        # Malformed token rejected before DB call
        calls_before = len(session.calls)
        r_bad = client.post(
            "/api/v1/auth/email/verify",
            json={"token": "not-a-valid-token"},
            headers=ORIGIN_HDR,
        )
        assert r_bad.status_code == 400
        assert r_bad.json()["error"]["code"] == "AUTH_TOKEN_INVALID"
        assert len(session.calls) == calls_before

    # DB rejects replayed/expired token with AUTH_TOKEN_INVALID
    db_exc = DBAPIError("stmt", {}, ProgrammingError("AUTH_TOKEN_INVALID"))
    s_err = _FakeAuthSession(exc=db_exc)
    with _build_test_app(s_err, sink) as client:
        r_replay = client.post(
            "/api/v1/auth/email/verify",
            json={"token": raw_token},
            headers=ORIGIN_HDR,
        )
        assert r_replay.status_code == 400
        assert r_replay.json()["error"]["code"] == "AUTH_TOKEN_INVALID"
        assert s_err.rolled_back is True


def test_register_rolls_back_on_sqlalchemy_error() -> None:
    session = _FakeAuthSession(exc=SQLAlchemyError("connection dropped secret-dsn"))
    sink = InMemoryEmailSink()
    with _build_test_app(session, sink) as client:
        res = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "Aarav",
                "email": "aarav@example.com",
                "password": _synthetic_passphrase(),
            },
            headers=ORIGIN_HDR,
        )
    assert res.status_code == 500
    assert res.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "secret-dsn" not in res.text
    assert session.rolled_back is True
    assert len(sink.messages) == 0
