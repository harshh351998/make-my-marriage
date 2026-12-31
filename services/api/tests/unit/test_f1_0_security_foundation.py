"""Comprehensive security behavior tests for F1.0 backend foundations."""

import io
import json
import logging
import secrets
from concurrent.futures import ThreadPoolExecutor

import pytest
from argon2 import PasswordHasher
from argon2.profiles import RFC_9106_LOW_MEMORY
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError, field_validator
from starlette.requests import Request

from app.core.auth_config import AuthSettings
from app.core.client_ip import extract_client_ip
from app.core.config import Settings
from app.core.csrf import verify_csrf_double_submit, verify_origin
from app.core.database import create_auth_engine, create_runtime_engine
from app.core.email import (
    ConsoleDevEmailSender,
    DisabledEmailSender,
    InMemoryEmailSink,
    build_email_sender,
)
from app.core.envelope import resolve_request_id
from app.core.errors import AppError
from app.core.logging import (
    REDACTED,
    RedactingJsonFormatter,
    configure_api_logger,
    redact_mapping,
)
from app.core.rate_limit import InMemoryRateLimiter
from app.core.security import (
    PasswordService,
    decode_and_hash_opaque_token,
    generate_opaque_token,
    normalize_email,
    validate_password_policy,
)
from app.main import create_app


def _make_request(
    *,
    headers: list[tuple[str, str]] | dict[str, str] | None = None,
    cookies: dict[str, str] | None = None,
    client_host: str | None = "127.0.0.1",
) -> Request:
    if isinstance(headers, dict):
        pairs = list(headers.items())
    else:
        pairs = list(headers or [])
    raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in pairs]
    if cookies:
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
        raw_headers.append((b"cookie", cookie_str.encode("latin-1")))
    scope: dict[str, object] = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/test",
        "headers": raw_headers,
    }
    if client_host is not None:
        scope["client"] = (client_host, 54321)
    return Request(scope)


# --- Config & environment matrix ---


def test_config_rejects_invalid_app_env_origin_and_trusted_proxy_ips() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="developement")  # type: ignore[arg-type]

    for bad_origin in [
        "*",
        "ftp://localhost:3000",
        "http://localhost:3000/subpath",
        "http://localhost:3000?x=1",
        "http://user:pass@localhost:3000",
    ]:
        with pytest.raises(ValidationError):
            Settings(_env_file=None, web_origin=bad_origin)

    with pytest.raises(ValidationError, match="invalid IP address"):
        Settings(_env_file=None, trusted_proxy_ips="127.0.0.1, not-an-ip")


def test_config_canonicalizes_ipv4_ipv6_and_ipv4_mapped_trusted_proxies() -> None:
    s = Settings(
        _env_file=None,
        trusted_proxy_ips="127.0.0.1, 0:0:0:0:0:0:0:1, ::ffff:127.0.0.1, ::1",
    )
    assert s.parsed_trusted_proxy_ips == frozenset({"127.0.0.1", "::1"})


def test_config_env_matrix_cookies_and_email_sink() -> None:
    dev = Settings(_env_file=None, app_env="development", web_origin="HTTP://LOCALHOST:3000/")
    assert dev.web_origin == "http://localhost:3000"
    assert dev.effective_cookie_secure is False
    assert dev.session_cookie_name == "mmm_session"
    assert dev.csrf_cookie_name == "mmm_csrf"
    assert isinstance(build_email_sender(dev), DisabledEmailSender)

    test_cfg = Settings(_env_file=None, app_env="test")
    assert test_cfg.effective_cookie_secure is False
    assert isinstance(build_email_sender(test_cfg), DisabledEmailSender)

    test_hmac_key = "test-otp-hmac-key-material-at-least-32-bytes"
    for env in ("staging", "production"):
        cfg = Settings(
            _env_file=None,
            app_env=env,  # type: ignore[arg-type]
            web_origin="https://app.example.com/",
            otp_hmac_key=test_hmac_key,
        )
        assert cfg.effective_cookie_secure is True
        assert cfg.session_cookie_name == "__Host-mmm_session"
        assert cfg.csrf_cookie_name == "__Host-mmm_csrf"
        with pytest.raises(ValidationError, match="MMM_OTP_HMAC_KEY"):
            Settings(
                _env_file=None,
                app_env=env,  # type: ignore[arg-type]
                web_origin="https://app.example.com",
            )
        with pytest.raises(ValidationError, match="MMM_COOKIE_SECURE"):
            Settings(
                _env_file=None,
                app_env=env,  # type: ignore[arg-type]
                web_origin="https://app.example.com",
                cookie_secure=False,
                otp_hmac_key=test_hmac_key,
            )
        with pytest.raises(ValidationError, match="https://"):
            Settings(
                _env_file=None,
                app_env=env,  # type: ignore[arg-type]
                web_origin="http://app.example.com",
                otp_hmac_key=test_hmac_key,
            )
        with pytest.raises(ValidationError, match="Console email adapter"):
            Settings(
                _env_file=None,
                app_env=env,  # type: ignore[arg-type]
                web_origin="https://app.example.com",
                email_adapter="console",
                dev_email_sink_enabled=True,
                otp_hmac_key=test_hmac_key,
            )

    # `test` and `development` without opt-in must also reject console sink
    with pytest.raises(ValidationError, match="Console email adapter"):
        Settings(
            _env_file=None,
            app_env="test",
            email_adapter="console",
            dev_email_sink_enabled=True,
        )
    with pytest.raises(ValidationError, match="Console email adapter"):
        Settings(
            _env_file=None,
            app_env="development",
            email_adapter="console",
            dev_email_sink_enabled=False,
        )


def test_console_email_sink_rejects_crlf_and_invalid_tokens() -> None:
    buf = io.StringIO()
    sender = ConsoleDevEmailSender(
        app_env="development",
        dev_email_sink_enabled=True,
        web_origin="http://localhost:3000",
        stream=buf,
    )
    sender.send_verification_email(
        recipient="test@example.com",
        raw_token="abc_123",
        raw_otp="042917",
    )
    sender.send_password_reset_email(recipient="test@example.com", raw_token="xyz-456")
    out = buf.getvalue()
    assert "DO NOT SHARE SCREENSHOTS" in out
    assert "/auth/verify-email#token=abc_123" in out
    assert "Verification Code (10 min): 042917" in out
    assert "/auth/reset-password#token=xyz-456" in out

    for bad_recipient in ["a@b.com\r\nForaged: yes", "a@b.com\nInjected", ""]:
        with pytest.raises(ValueError):
            sender.send_verification_email(recipient=bad_recipient, raw_token="abc_123")

    for bad_token in ["abc\nforged", "abc&evil=1", "has spaces", ""]:
        with pytest.raises(ValueError):
            sender.send_password_reset_email(recipient="test@example.com", raw_token=bad_token)

    with pytest.raises(RuntimeError, match="refused to initialize"):
        ConsoleDevEmailSender(
            app_env="staging",
            dev_email_sink_enabled=True,
            web_origin="https://app.example.com",
        )

    mem = InMemoryEmailSink()
    mem.send_verification_email(recipient="a@example.com", raw_token="t1")
    assert len(mem.messages) == 1
    assert mem.messages[0].kind == "email_verification"


# --- Database timeouts ---


def test_database_engines_and_main_wire_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[dict[str, object]] = []

    def fake_create_engine(_url: object, **kwargs: object) -> object:
        captured.append(kwargs["connect_args"])  # type: ignore[arg-type]
        return object()

    monkeypatch.setattr("app.core.database.create_engine", fake_create_engine)
    runtime_settings = Settings(
        _env_file=None,
        db_password="rt",
        db_connect_timeout_seconds=7,
        db_statement_timeout_ms=8000,
        db_lock_timeout_ms=2500,
    )
    auth_settings = AuthSettings(_env_file=None, db_password="au")

    create_runtime_engine(runtime_settings)
    create_auth_engine(
        auth_settings,
        connect_timeout_seconds=6,
        statement_timeout_ms=4000,
        lock_timeout_ms=1500,
    )
    assert captured[0]["connect_timeout"] == 7
    assert "statement_timeout=8000" in str(captured[0]["options"])
    assert "lock_timeout=2500" in str(captured[0]["options"])
    assert captured[1]["connect_timeout"] == 6
    assert "statement_timeout=4000" in str(captured[1]["options"])
    assert "lock_timeout=1500" in str(captured[1]["options"])

    # Verify main.py forwards Settings timeout values to BOTH pools
    captured.clear()
    fake_engine_obj = type("FakeEngine", (), {"dispose": lambda self: None})()
    monkeypatch.setattr(
        "app.core.database.create_engine",
        lambda _u, **kw: (captured.append(kw["connect_args"]) or fake_engine_obj),
    )  # type: ignore[arg-type]
    app = create_app(
        settings_provider=lambda: runtime_settings,
        auth_settings_provider=lambda: auth_settings,
    )
    with TestClient(app):
        pass
    assert len(captured) == 2
    assert captured[0]["connect_timeout"] == 7
    assert captured[1]["connect_timeout"] == 7
    assert "statement_timeout=8000" in str(captured[1]["options"])
    assert "lock_timeout=2500" in str(captured[1]["options"])


# --- Trusted proxy & client IP ---


def test_extract_client_ip_ipv4_ipv6_mapped_and_spoof_resistance() -> None:
    # Canonical IPv6 peer matches non-canonical trusted list
    req_v6 = _make_request(
        headers={"X-Forwarded-For": "203.0.113.5"},
        client_host="0:0:0:0:0:0:0:1",
    )
    assert (
        extract_client_ip(
            req_v6,
            trusted_proxy_hops=1,
            trusted_proxy_ips=frozenset({"::1"}),
        )
        == "203.0.113.5"
    )

    # IPv4-mapped IPv6 peer matches IPv4 trusted entry
    req_mapped = _make_request(
        headers={"X-Forwarded-For": "203.0.113.9"},
        client_host="::ffff:127.0.0.1",
    )
    assert (
        extract_client_ip(
            req_mapped,
            trusted_proxy_hops=1,
            trusted_proxy_ips=frozenset({"127.0.0.1"}),
        )
        == "203.0.113.9"
    )

    # Invalid entry in chain MUST fail closed to direct peer (no index shift!)
    req_garbage = _make_request(
        headers={"X-Forwarded-For": "203.0.113.99, GARBAGE, 198.51.100.5"},
        client_host="127.0.0.1",
    )
    assert (
        extract_client_ip(
            req_garbage,
            trusted_proxy_hops=2,
            trusted_proxy_ips=frozenset({"127.0.0.1"}),
        )
        == "127.0.0.1"
    )

    # Fewer entries than hops MUST fail closed to direct peer (never chain[0])
    req_short = _make_request(
        headers={"X-Forwarded-For": "203.0.113.99"},
        client_host="127.0.0.1",
    )
    assert (
        extract_client_ip(
            req_short,
            trusted_proxy_hops=2,
            trusted_proxy_ips=frozenset({"127.0.0.1"}),
        )
        == "127.0.0.1"
    )

    # Duplicate X-Forwarded-For headers MUST fail closed
    req_dup = _make_request(
        headers=[("X-Forwarded-For", "203.0.113.1"), ("X-Forwarded-For", "203.0.113.2")],
        client_host="127.0.0.1",
    )
    assert (
        extract_client_ip(
            req_dup,
            trusted_proxy_hops=1,
            trusted_proxy_ips=frozenset({"127.0.0.1"}),
        )
        == "127.0.0.1"
    )

    # Missing client -> "unknown"
    req_no_client = _make_request(client_host=None)
    assert (
        extract_client_ip(
            req_no_client,
            trusted_proxy_hops=1,
            trusted_proxy_ips=frozenset({"127.0.0.1"}),
        )
        == "unknown"
    )

    # Untrusted peer cannot spoof XFF
    req_untrusted = _make_request(
        headers={"X-Forwarded-For": "203.0.113.99"},
        client_host="198.51.100.10",
    )
    assert (
        extract_client_ip(
            req_untrusted,
            trusted_proxy_hops=1,
            trusted_proxy_ips=frozenset({"127.0.0.1"}),
        )
        == "198.51.100.10"
    )


# --- Password, Unicode, dummy verify & opaque tokens ---


def test_password_unicode_boundaries_and_production_defaults() -> None:
    assert validate_password_policy("नमस्ते wedding 2026!") == "नमस्ते wedding 2026!"
    emoji_128 = "💍" * 128
    assert validate_password_policy(emoji_128) == emoji_128
    for bad in ["", " " * 16, "short", "a" * 129]:
        with pytest.raises(AppError) as exc_info:
            validate_password_policy(bad)
        assert exc_info.value.status_code == 422

    # Default PasswordService() must use RFC 9106 low-memory parameters
    prod_service = PasswordService()
    prod_hash = prod_service.hash_password("Correct horse battery 2026!")
    assert prod_hash.startswith("$argon2id$v=19$m=65536,t=3,p=4$")
    assert prod_service.needs_rehash(prod_hash) is False
    assert prod_service.needs_rehash("not-a-valid-hash") is True

    fast_service = PasswordService(
        hasher=PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    )
    h = fast_service.hash_password("नमस्ते wedding 2026!")
    assert fast_service.verify_password(h, "नमस्ते wedding 2026!") is True
    assert fast_service.verify_password(h, "Wrong 2026!") is False
    assert fast_service.verify_dummy("नमस्ते wedding 2026!") is False
    assert fast_service.needs_rehash(prod_hash) is True


def test_opaque_token_roundtrip_and_strict_rejection() -> None:
    token, digest = generate_opaque_token()
    assert len(token) == 43
    assert len(digest) == 32
    assert decode_and_hash_opaque_token(token) == digest
    assert normalize_email("  Alice@Example.COM ") == "alice@example.com"

    for bad in ["", "short", "a" * 44, "a" * 42 + "=", "!" * 43, "A" * 42 + "B"]:
        with pytest.raises(AppError) as exc_info:
            decode_and_hash_opaque_token(bad)
        assert exc_info.value.code == "AUTH_TOKEN_INVALID"


# --- CSRF edge cases ---


def test_csrf_edge_cases_null_empty_subdomain_and_referer() -> None:
    ok_req = _make_request(
        headers={"Origin": "http://localhost:3000", "X-CSRF-Token": "tok-1"},
        cookies={"mmm_csrf": "tok-1"},
    )
    verify_csrf_double_submit(
        ok_req,
        allowed_origin="http://localhost:3000",
        csrf_cookie_name="mmm_csrf",
    )

    # Referer fallback allowed when Origin header is completely absent
    verify_origin(
        _make_request(headers={"Referer": "http://localhost:3000/auth/login?next=/"}),
        allowed_origin="http://localhost:3000",
    )

    # Empty Origin header must NOT fall back to Referer
    for bad_req in [
        _make_request(
            headers={"Origin": "", "Referer": "http://localhost:3000/auth/login"},
            cookies={"mmm_csrf": "tok-1"},
        ),
        _make_request(
            headers={"Origin": "null", "X-CSRF-Token": "tok-1"},
            cookies={"mmm_csrf": "tok-1"},
        ),
        _make_request(
            headers={"Origin": "http://localhost:3000.evil.com", "X-CSRF-Token": "tok-1"},
            cookies={"mmm_csrf": "tok-1"},
        ),
        _make_request(
            headers={"Origin": "http://127.0.0.1:3000", "X-CSRF-Token": "tok-1"},
            cookies={"mmm_csrf": "tok-1"},
        ),
        _make_request(
            headers={"Origin": "http://localhost:3000", "X-CSRF-Token": "tok-1"},
            cookies={},
        ),
        _make_request(
            headers={"Origin": "http://localhost:3000", "X-CSRF-Token": "wrong"},
            cookies={"mmm_csrf": "tok-1"},
        ),
    ]:
        with pytest.raises(AppError) as exc_info:
            verify_csrf_double_submit(
                bad_req,
                allowed_origin="http://localhost:3000",
                csrf_cookie_name="mmm_csrf",
            )
        assert exc_info.value.status_code == 403
        assert exc_info.value.code == "CSRF_VALIDATION_FAILED"


# --- Rate limiter concurrency, cleanup & key-flood defense ---


def test_rate_limiter_never_evicts_active_buckets_and_purges_expired() -> None:
    now = 100.0
    limiter = InMemoryRateLimiter(clock=lambda: now, max_keys=2)
    limiter.enforce("victim", limit=2, window_seconds=60)
    limiter.enforce("victim", limit=2, window_seconds=60)
    limiter.enforce("other", limit=2, window_seconds=60)

    # Flooding a 3rd key while capacity is full MUST fail closed, NOT evict "victim"
    with pytest.raises(AppError) as flood_exc:
        limiter.enforce("flood-1", limit=2, window_seconds=60)
    assert flood_exc.value.status_code == 429

    # "victim" remains locked out!
    with pytest.raises(AppError) as victim_exc:
        limiter.enforce("victim", limit=2, window_seconds=60)
    assert victim_exc.value.status_code == 429
    assert int(victim_exc.value.headers["Retry-After"]) >= 1  # type: ignore[index]

    # Once expired, purge frees capacity cleanly
    now = 161.0
    limiter.enforce("new-key", limit=2, window_seconds=60)


def test_rate_limiter_thread_safety_under_concurrency() -> None:
    limiter = InMemoryRateLimiter(max_keys=100)

    def attempt(_i: int) -> bool:
        allowed, _ = limiter.check_and_record("shared", limit=5, window_seconds=60)
        return allowed

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(attempt, range(40)))

    assert results.count(True) == 5
    assert results.count(False) == 35


# --- Logging redaction, handler idempotency, request ID & 422/HTTP envelopes ---


def test_logging_redacts_nested_arrays_cookies_auth_and_urls() -> None:
    pw_probe = f"synthetic-{secrets.token_hex(6)}"
    nested = redact_mapping(
        {
            "items": [
                f"password={pw_probe}",
                ("Authorization: Basic dXNlcjpwYXNz",),
                {"secret": "s1", "ok": "keep"},
            ],
            "note": "Cookie: a=1; mmm_session=REAL_SESSION; mmm_csrf=REAL_CSRF",
            "url": "GET /auth/verify-email?token=RAW_TOK&next=/ok",
            "dsn": "postgresql://mmm:secret-pw@127.0.0.1/db",
            "set_hdr": "Set-Cookie: __Host-mmm_session=ABC; HttpOnly",
            "standalone": "mmm_session=LEAKED_VAL",
            "bearer": "Authorization: Bearer JWT_SECRET",
        }
    )
    serialized = json.dumps(nested)
    for forbidden in (
        pw_probe,
        "dXNlcjpwYXNz",
        "s1",
        "REAL_SESSION",
        "REAL_CSRF",
        "RAW_TOK",
        "secret-pw",
        "ABC",
        "LEAKED_VAL",
        "JWT_SECRET",
    ):
        assert forbidden not in serialized
    assert nested["items"][2]["ok"] == "keep"
    assert nested["items"][2]["secret"] == REDACTED


def test_logger_handler_attached_once_across_create_app_calls() -> None:
    logger = logging.getLogger("mmm.api")
    before = [h for h in logger.handlers if getattr(h, "_mmm_redacting_handler", False)]
    create_app(
        settings_provider=lambda: Settings(_env_file=None, db_password=None),
        auth_settings_provider=lambda: AuthSettings(_env_file=None, db_password=None),
        password_service_factory=lambda: PasswordService(
            hasher=PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
        ),
    )
    create_app(
        settings_provider=lambda: Settings(_env_file=None, db_password=None),
        auth_settings_provider=lambda: AuthSettings(_env_file=None, db_password=None),
        password_service_factory=lambda: PasswordService(
            hasher=PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
        ),
    )
    after = [h for h in logger.handlers if getattr(h, "_mmm_redacting_handler", False)]
    assert len(after) == 1
    assert isinstance(after[0].formatter, RedactingJsonFormatter)
    assert len(before) <= 1
    configure_api_logger("mmm.api")
    assert len([h for h in logger.handlers if getattr(h, "_mmm_redacting_handler", False)]) == 1


def test_validation_error_duplicate_request_id_and_route_template_logging(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fast_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    app = create_app(
        settings_provider=lambda: Settings(_env_file=None, db_password=None),
        auth_settings_provider=lambda: AuthSettings(_env_file=None, db_password=None),
        password_service_factory=lambda: PasswordService(hasher=fast_hasher),
    )

    class SecretPayload(BaseModel):
        password: str

        @field_validator("password")
        @classmethod
        def custom_bad(cls, value: str) -> str:
            # Intentionally simulate a custom validator echoing the secret value
            raise ValueError(f"Rejected raw secret: {value}")

    @app.post("/api/v1/secret-check")
    def secret_check(payload: SecretPayload) -> dict[str, str]:
        return {"ok": str(len(payload.password))}

    @app.get("/api/v1/items/{item_id}")
    def item_boom(item_id: str) -> None:
        raise RuntimeError(f"password=never-leak-{item_id}")

    with TestClient(app, raise_server_exceptions=False) as client:
        # 1. Custom validator message echoing secret password MUST be suppressed
        r_bad = client.post(
            "/api/v1/secret-check",
            json={"password": "SuperSecretPassword!99"},
            headers={"X-Request-ID": "req_val_0001"},
        )
        assert r_bad.status_code == 422
        assert r_bad.headers["x-request-id"] == "req_val_0001"
        assert "SuperSecretPassword!99" not in r_bad.text
        assert r_bad.json()["error"]["code"] == "VALIDATION_ERROR"

        # 2. Duplicate X-Request-ID headers must be rejected in favor of a fresh UUID
        r_dup = client.get(
            "/api/v1/missing",
            headers=[("X-Request-ID", "dup_one_1"), ("X-Request-ID", "dup_two_2")],
        )
        assert r_dup.status_code == 404
        assert r_dup.headers["x-request-id"] not in {"dup_one_1", "dup_two_2"}
        assert r_dup.json()["error"]["code"] == "RESOURCE_NOT_FOUND"

        # 3. Non-/api/v1 HTTP 404 returns minimal {"detail": ...} (consistent with 500)
        r_health_404 = client.get("/health/unknown")
        assert r_health_404.status_code == 404
        assert "detail" in r_health_404.json()
        assert "success" not in r_health_404.json()

        # 4. Unhandled 500 logs route template (not raw item_id) and redacts error message
        with caplog.at_level(logging.ERROR, logger="mmm.api"):
            r_500 = client.get(
                "/api/v1/items/raw-secret-id",
                headers={"X-Request-ID": "req_err_0002"},
            )
        assert r_500.status_code == 500
        assert r_500.headers["x-request-id"] == "req_err_0002"
        assert "never-leak" not in r_500.text
        assert "raw-secret-id" not in json.dumps(
            [r.__dict__ for r in caplog.records if r.name == "mmm.api"], default=str
        )
        err_records = [r for r in caplog.records if r.name == "mmm.api"]
        assert len(err_records) == 1
        assert getattr(err_records[0], "route", None) == "/api/v1/items/{item_id}"


def test_resolve_request_id_bounds() -> None:
    assert resolve_request_id("req_12345678") == "req_12345678"
    assert resolve_request_id("bad header with spaces!") != "bad header with spaces!"
    assert resolve_request_id("x" * 65) != "x" * 65
    assert RFC_9106_LOW_MEMORY.memory_cost == 65536
