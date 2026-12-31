"""Unit & security tests for F1.2.1 6-digit email OTP, HMAC key & redaction."""

import logging
from typing import Any
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.auth_config import AuthSettings
from app.core.config import Settings
from app.core.database import get_auth_db_session
from app.core.email import InMemoryEmailSink
from app.core.logging import redact_mapping, redact_string
from app.core.security import OtpHmacService, PasswordService, build_otp_hmac_service
from app.main import create_app

ORIGIN_HDR = {"Origin": "http://localhost:3000"}
TEST_HMAC_KEY = b"unit-test-otp-hmac-key-at-least-32-bytes"


class _FakeResult:
    def __init__(self, row_val: Any = None) -> None:
        self._row = row_val

    def one_or_none(self) -> Any:
        return self._row


class _FakeOtpSession:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.commits = 0
        self.rollbacks = 0

    def execute(self, stmt: Any, params: dict[str, Any]) -> _FakeResult:
        sql = str(stmt)
        self.calls.append((sql, dict(params)))
        return self._handler(sql, params)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1


def _build_client(
    handler: Any,
    *,
    otp_limit: int = 10,
) -> tuple[TestClient, _FakeOtpSession, OtpHmacService]:
    session = _FakeOtpSession(handler)
    hmac_service = OtpHmacService(TEST_HMAC_KEY)
    settings = Settings(
        _env_file=None,
        app_env="test",
        web_origin="http://localhost:3000",
        otp_verify_rate_limit_max=otp_limit,
    )
    fast_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    app = create_app(
        settings_provider=lambda: settings,
        auth_settings_provider=lambda: AuthSettings(_env_file=None, db_password=None),
        password_service_factory=lambda: PasswordService(hasher=fast_hasher),
        email_sender_factory=lambda _s: InMemoryEmailSink(),
        otp_hmac_service_factory=lambda _s: hmac_service,
    )

    def override_auth_session():  # type: ignore[no-untyped-def]
        yield session

    app.dependency_overrides[get_auth_db_session] = override_auth_session
    return TestClient(app, raise_server_exceptions=False), session, hmac_service


def test_otp_hmac_service_domain_separation_and_fail_closed() -> None:
    svc = OtpHmacService(TEST_HMAC_KEY)
    u1, u2 = uuid4(), uuid4()
    c1, c2 = uuid4(), uuid4()

    d_base = svc.compute_digest(user_id=u1, challenge_id=c1, otp_code="042917")
    assert len(d_base) == 32
    assert d_base != svc.compute_digest(user_id=u2, challenge_id=c1, otp_code="042917")
    assert d_base != svc.compute_digest(user_id=u1, challenge_id=c2, otp_code="042917")
    assert d_base != svc.compute_digest(user_id=u1, challenge_id=c1, otp_code="042918")

    with pytest.raises(RuntimeError, match="MMM_OTP_HMAC_KEY"):
        build_otp_hmac_service(app_env="production", configured_key=None)
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        build_otp_hmac_service(app_env="development", configured_key="too-short")
    with pytest.raises(ValidationError, match="at least 32 characters"):
        Settings(_env_file=None, app_env="development", otp_hmac_key="short-key")


def test_register_rejects_mismatched_confirm_password() -> None:
    def never_called(sql: str, _p: dict[str, Any]) -> _FakeResult:
        raise AssertionError(f"DB must not be called on mismatched confirm_password: {sql}")

    client, _, _ = _build_client(never_called)
    with client:
        res = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "Aarav",
                "email": "aarav@example.test",
                "password": "ValidPassphrase!2026",
                "confirm_password": "DifferentPassphrase!2026",
            },
            headers=ORIGIN_HDR,
        )
    assert res.status_code == 422
    assert "ValidPassphrase" not in res.text
    assert "DifferentPassphrase" not in res.text


def test_verify_email_otp_happy_path_commits_and_checks_domain_hmac(
    caplog: pytest.LogCaptureFixture,
) -> None:
    uid = uuid4()
    cid = uuid4()
    secret_otp = "042917"
    expected_digest = OtpHmacService(TEST_HMAC_KEY).compute_digest(
        user_id=uid,
        challenge_id=cid,
        otp_code=secret_otp,
    )

    def handler(sql: str, params: dict[str, Any]) -> _FakeResult:
        if "get_live_email_otp_for_verify" in sql:
            return _FakeResult(row_val=(uid, cid))
        if "verify_email_otp_attempt" in sql:
            assert params["otp_digest"] == expected_digest
            return _FakeResult(row_val=(True, "ACTIVE", "2026-12-30T12:00:00Z"))
        raise AssertionError(sql)

    client, session, _ = _build_client(handler)
    with client, caplog.at_level(logging.DEBUG, logger="mmm.api"):
        res = client.post(
            "/api/v1/auth/email/verify-otp",
            json={"email": "Aarav@Example.TEST", "otp_code": secret_otp},
            headers=ORIGIN_HDR,
        )

    assert res.status_code == 200
    assert res.json()["data"] == {"account_status": "ACTIVE", "email_verified": True}
    assert session.commits == 1
    assert session.rollbacks == 0
    assert secret_otp not in res.text
    assert secret_otp not in caplog.text


def test_verify_email_otp_mismatch_commits_attempt_and_returns_generic_400() -> None:
    uid = uuid4()
    cid = uuid4()

    def handler(sql: str, _params: dict[str, Any]) -> _FakeResult:
        if "get_live_email_otp_for_verify" in sql:
            return _FakeResult(row_val=(uid, cid))
        if "verify_email_otp_attempt" in sql:
            return _FakeResult(row_val=(False, None, None))
        raise AssertionError(sql)

    client, session, _ = _build_client(handler)
    with client:
        res = client.post(
            "/api/v1/auth/email/verify-otp",
            json={"email": "aarav@example.test", "otp_code": "111111"},
            headers=ORIGIN_HDR,
        )

    assert res.status_code == 400
    assert res.json()["error"]["code"] == "AUTH_OTP_INVALID"
    # MUST commit so DB attempt_count increment & 5-attempt lockout are persisted.
    assert session.commits == 1
    assert session.rollbacks == 0


def test_verify_email_otp_missing_user_malformed_and_rate_limit() -> None:
    def missing_handler(sql: str, _params: dict[str, Any]) -> _FakeResult:
        if "get_live_email_otp_for_verify" in sql:
            return _FakeResult(row_val=None)
        raise AssertionError(sql)

    client, session, _ = _build_client(missing_handler, otp_limit=2)
    with client:
        # Malformed OTP -> 422 before DB call
        r_bad = client.post(
            "/api/v1/auth/email/verify-otp",
            json={"email": "aarav@example.test", "otp_code": "12ab56"},
            headers=ORIGIN_HDR,
        )
        assert r_bad.status_code == 422
        assert len(session.calls) == 0

        # Unknown email / missing live challenge -> generic 400 (rate limit #1 & #2)
        for _ in range(2):
            r_missing = client.post(
                "/api/v1/auth/email/verify-otp",
                json={"email": "unknown@example.test", "otp_code": "123456"},
                headers=ORIGIN_HDR,
            )
            assert r_missing.status_code == 400
            assert r_missing.json()["error"]["code"] == "AUTH_OTP_INVALID"
        assert session.commits == 2

        # Next attempt hits rate limit -> 429
        r_429 = client.post(
            "/api/v1/auth/email/verify-otp",
            json={"email": "unknown@example.test", "otp_code": "123456"},
            headers=ORIGIN_HDR,
        )
        assert r_429.status_code == 429


def test_logging_redacts_otp_and_hmac_key() -> None:
    cleaned = redact_mapping({"otp_code": "042917", "hmac_key": "super-secret-key", "ok": "yes"})
    assert cleaned["otp_code"] == "[REDACTED]"
    assert cleaned["hmac_key"] == "[REDACTED]"
    assert cleaned["ok"] == "yes"
    assert "042917" not in redact_string("failed otp_code=042917")
    assert "042917" not in redact_string("https://example.test?otp=042917&a=1")
