"""Unit and security tests for F1.2 login, sessions, logout, and password recovery."""

from datetime import UTC, datetime, timedelta
from io import StringIO
from typing import Any
from uuid import uuid4

from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.auth_config import AuthSettings
from app.core.config import Settings
from app.core.database import get_auth_db_session
from app.core.email import ConsoleDevEmailSender, InMemoryEmailSink
from app.core.security import PasswordService, generate_opaque_token
from app.main import create_app

ORIGIN_HDR = {"Origin": "http://localhost:3000"}
HTTPS_ORIGIN_HDR = {"Origin": "https://app.makemymarriage.example"}


class _FakeResult:
    def __init__(self, *, rows: list[tuple[Any, ...]] | None = None, scalar: Any = None) -> None:
        self._rows = rows or []
        self._scalar = scalar

    def one_or_none(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def all(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def scalar_one(self) -> Any:
        return self._scalar


class _FakeSession:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.commits = 0
        self.rollbacks = 0

    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _FakeResult:
        sql = str(statement)
        p = params or {}
        self.calls.append((sql, p))
        return self._handler(sql, p, self.calls)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1


class _SpyPasswordService(PasswordService):
    def __init__(self, hasher: PasswordHasher) -> None:
        super().__init__(hasher=hasher)
        self.verify_calls = 0
        self.dummy_calls = 0

    def verify_password(self, stored_hash: str, candidate_password: str) -> bool:
        if stored_hash != self._dummy_hash:
            self.verify_calls += 1
        return super().verify_password(stored_hash, candidate_password)

    def verify_dummy(self, candidate_password: str) -> bool:
        self.dummy_calls += 1
        return super().verify_dummy(candidate_password)


def _make_client(
    handler: Any,
    *,
    sink: InMemoryEmailSink | None = None,
    app_env: str = "development",
    web_origin: str = "http://localhost:3000",
    cookie_secure: bool | None = False,
    login_limit: int = 5,
    challenge_limit: int = 3,
) -> tuple[TestClient, _FakeSession, _SpyPasswordService, InMemoryEmailSink]:
    fast_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    spy_pw = _SpyPasswordService(fast_hasher)
    email_sink = sink if sink is not None else InMemoryEmailSink()
    fake_session = _FakeSession(handler)

    otp_key = (
        "test-otp-hmac-key-material-at-least-32-bytes"
        if app_env in {"staging", "production"}
        else None
    )
    settings = Settings(
        _env_file=None,
        app_env=app_env,  # type: ignore[arg-type]
        web_origin=web_origin,
        cookie_secure=cookie_secure,
        login_rate_limit_max=login_limit,
        challenge_rate_limit_max=challenge_limit,
        otp_hmac_key=otp_key,
    )
    app = create_app(
        settings_provider=lambda: settings,
        auth_settings_provider=lambda: AuthSettings(_env_file=None, db_password=None),
        password_service_factory=lambda: spy_pw,
        email_sender_factory=lambda _s: email_sink,
    )

    def override_auth_db() -> Any:
        yield fake_session

    app.dependency_overrides[get_auth_db_session] = override_auth_db
    return TestClient(app, raise_server_exceptions=False), fake_session, spy_pw, email_sink


def test_console_email_sender_uses_fragment_for_verify_and_reset() -> None:
    buf = StringIO()
    sender = ConsoleDevEmailSender(
        app_env="development",
        dev_email_sink_enabled=True,
        web_origin="http://localhost:3000",
        stream=buf,
    )
    token, _ = generate_opaque_token()
    sender.send_verification_email(recipient="u@example.test", raw_token=token, raw_otp="123456")
    sender.send_password_reset_email(recipient="u@example.test", raw_token=token)
    output = buf.getvalue()

    assert f"Action URL: http://localhost:3000/auth/verify-email#token={token}" in output
    assert "Verification Code (10 min): 123456" in output
    assert f"Action URL: http://localhost:3000/auth/reset-password#token={token}" in output


def test_login_sets_cookies_and_production_uses_host_prefix_and_secure() -> None:
    fast_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    pw_hash = fast_hasher.hash("ValidPassphrase!2026")
    uid = uuid4()
    sid = uuid4()
    now = datetime.now(UTC)

    def handler(sql: str, _p: dict[str, Any], _calls: Any) -> _FakeResult:
        if "lookup_login_credential" in sql:
            return _FakeResult(rows=[(uid, pw_hash, "ACTIVE", now, 1)])
        if "create_user_session" in sql:
            return _FakeResult(rows=[(sid, uid)])
        raise AssertionError(f"Unexpected SQL: {sql}")

    # Dev cookies (http://localhost)
    client, session, spy, _ = _make_client(handler)
    with client:
        res = client.post(
            "/api/v1/auth/login",
            json={"email": "couple@example.test", "password": "ValidPassphrase!2026"},
            headers=ORIGIN_HDR,
        )
    assert res.status_code == 200
    assert res.json()["data"]["user"] == {
        "id": str(uid),
        "account_status": "ACTIVE",
        "email_verified": True,
    }
    assert "display_name" not in res.json()["data"]["user"]
    set_cookies = res.headers.get_list("set-cookie")
    assert len(set_cookies) == 2
    assert any(
        c.startswith("mmm_session=") and "HttpOnly" in c and "SameSite=lax" in c
        for c in set_cookies
    )
    assert any(
        c.startswith("mmm_csrf=") and "HttpOnly" not in c and "SameSite=lax" in c
        for c in set_cookies
    )
    assert spy.verify_calls == 1
    assert spy.dummy_calls == 0
    assert session.commits == 1

    # Production cookies (https)
    prod_client, _, _, _ = _make_client(
        handler,
        app_env="production",
        web_origin="https://app.makemymarriage.example",
        cookie_secure=True,
    )
    with prod_client:
        prod_res = prod_client.post(
            "/api/v1/auth/login",
            json={"email": "couple@example.test", "password": "ValidPassphrase!2026"},
            headers=HTTPS_ORIGIN_HDR,
        )
    assert prod_res.status_code == 200
    prod_cookies = prod_res.headers.get_list("set-cookie")
    assert any(
        c.startswith("__Host-mmm_session=") and "HttpOnly" in c and "Secure" in c
        for c in prod_cookies
    )
    assert any(
        c.startswith("__Host-mmm_csrf=") and "Secure" in c and "HttpOnly" not in c
        for c in prod_cookies
    )


def test_login_timing_equalization_for_unknown_and_non_active_accounts() -> None:
    fast_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    pw_hash = fast_hasher.hash("ValidPassphrase!2026")
    uid = uuid4()
    now = datetime.now(UTC)

    # Unknown user -> dummy verify called.
    def missing_handler(sql: str, _p: dict[str, Any], _calls: Any) -> _FakeResult:
        if "lookup_login_credential" in sql:
            return _FakeResult(rows=[])
        raise AssertionError(sql)

    client, _, spy, _ = _make_client(missing_handler)
    with client:
        res = client.post(
            "/api/v1/auth/login",
            json={"email": "missing@example.test", "password": "ValidPassphrase!2026"},
            headers=ORIGIN_HDR,
        )
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"
    assert spy.dummy_calls == 1
    assert spy.verify_calls == 0

    # Existing PENDING_EMAIL / SUSPENDED / LOCKED -> verify_password MUST run BEFORE status reject.
    for status, verified_at in [
        ("PENDING_EMAIL", None),
        ("SUSPENDED", now),
        ("LOCKED", now),
    ]:

        def status_handler(
            sql: str, _p: dict[str, Any], _calls: Any, _s: str = status, _v: Any = verified_at
        ) -> _FakeResult:
            if "lookup_login_credential" in sql:
                return _FakeResult(rows=[(uid, pw_hash, _s, _v, 1)])
            raise AssertionError(sql)

        c, _, s, _ = _make_client(status_handler)
        with c:
            r = c.post(
                "/api/v1/auth/login",
                json={"email": "user@example.test", "password": "ValidPassphrase!2026"},
                headers=ORIGIN_HDR,
            )
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"
        assert s.verify_calls == 1
        assert s.dummy_calls == 0


def test_login_old_cookie_malformed_continues_and_db_failure_fails_closed() -> None:
    fast_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    pw_hash = fast_hasher.hash("ValidPassphrase!2026")
    uid = uuid4()
    sid = uuid4()
    now = datetime.now(UTC)

    # 1. Malformed cookie -> skip revoke RPC, issue fresh session.
    def ok_handler(sql: str, _p: dict[str, Any], _calls: Any) -> _FakeResult:
        if "lookup_login_credential" in sql:
            return _FakeResult(rows=[(uid, pw_hash, "ACTIVE", now, 1)])
        if "revoke_user_session" in sql:
            raise AssertionError("Malformed cookie must not hit revoke RPC")
        if "create_user_session" in sql:
            return _FakeResult(rows=[(sid, uid)])
        raise AssertionError(sql)

    c1, _, _, _ = _make_client(ok_handler)
    with c1:
        r1 = c1.post(
            "/api/v1/auth/login",
            json={"email": "u@example.test", "password": "ValidPassphrase!2026"},
            headers={**ORIGIN_HDR, "Cookie": "mmm_session=not-a-valid-token"},
        )
    assert r1.status_code == 200
    assert any(c.startswith("mmm_session=") for c in r1.headers.get_list("set-cookie"))

    # 2. Valid old cookie + unexpected DB failure on revoke -> FAIL CLOSED (500, no new cookies).
    old_token, _ = generate_opaque_token()

    def failing_revoke_handler(sql: str, _p: dict[str, Any], _calls: Any) -> _FakeResult:
        if "lookup_login_credential" in sql:
            return _FakeResult(rows=[(uid, pw_hash, "ACTIVE", now, 1)])
        if "revoke_user_session" in sql:
            raise OperationalError("SELECT", {}, Exception("connection dropped"))
        if "create_user_session" in sql:
            raise AssertionError("Must NOT create new session when old revoke errors unexpectedly")
        raise AssertionError(sql)

    c2, sess2, _, _ = _make_client(failing_revoke_handler)
    with c2:
        r2 = c2.post(
            "/api/v1/auth/login",
            json={"email": "u@example.test", "password": "ValidPassphrase!2026"},
            headers={**ORIGIN_HDR, "Cookie": f"mmm_session={old_token}"},
        )
    assert r2.status_code == 500
    assert r2.json()["error"]["code"] == "INTERNAL_ERROR"
    assert not r2.headers.get_list("set-cookie")
    assert sess2.rollbacks >= 1
    assert sess2.commits == 0


def test_login_rate_limits_before_argon2id() -> None:
    def missing_handler(sql: str, _p: dict[str, Any], _calls: Any) -> _FakeResult:
        if "lookup_login_credential" in sql:
            return _FakeResult(rows=[])
        raise AssertionError(sql)

    client, _, spy, _ = _make_client(missing_handler, login_limit=2)
    with client:
        for _ in range(2):
            r = client.post(
                "/api/v1/auth/login",
                json={"email": "limit@example.test", "password": "WrongPassword!2026"},
                headers=ORIGIN_HDR,
            )
            assert r.status_code == 401
        r_blocked = client.post(
            "/api/v1/auth/login",
            json={"email": "limit@example.test", "password": "WrongPassword!2026"},
            headers=ORIGIN_HDR,
        )
    assert r_blocked.status_code == 429
    assert spy.dummy_calls == 2
    assert spy.verify_calls == 0


def test_me_sessions_csrf_logout_and_logout_all() -> None:
    uid = uuid4()
    sid_cur = uuid4()
    sid_other = uuid4()
    now = datetime.now(UTC)
    tok, _ = generate_opaque_token()
    csrf_tok, _ = generate_opaque_token()

    def handler(sql: str, params: dict[str, Any], _calls: Any) -> _FakeResult:
        if "resolve_user_session" in sql:
            return _FakeResult(
                rows=[
                    (
                        sid_cur,
                        uid,
                        "ACTIVE",
                        now,
                        now + timedelta(hours=12),
                        now + timedelta(days=7),
                    )
                ]
            )
        if "list_user_sessions" in sql:
            if "SELECT id, is_current" in sql:
                return _FakeResult(rows=[(sid_cur, True), (sid_other, False)])
            return _FakeResult(
                rows=[
                    (sid_cur, now, now, now + timedelta(hours=12), now + timedelta(days=7), True),
                    (
                        sid_other,
                        now - timedelta(hours=1),
                        now,
                        now + timedelta(hours=11),
                        now + timedelta(days=6),
                        False,
                    ),
                ]
            )
        if "revoke_user_session(:session_digest, :target_session_id)" in sql:
            return _FakeResult(
                scalar=(params["target_session_id"] in {str(sid_cur), str(sid_other)})
            )
        if "revoke_user_session(:session_digest)" in sql:
            return _FakeResult(scalar=True)
        if "revoke_all_user_sessions" in sql:
            return _FakeResult(scalar=2)
        raise AssertionError(sql)

    client, _, _, _ = _make_client(handler)
    with client:
        # GET /me without cookie -> 401
        r_no_auth = client.get("/api/v1/auth/me")
        assert r_no_auth.status_code == 401

        # GET /me with valid cookie -> 200 (no display_name)
        r_me = client.get("/api/v1/auth/me", headers={"Cookie": f"mmm_session={tok}"})
        assert r_me.status_code == 200
        assert r_me.json()["data"]["session_id"] == str(sid_cur)

        # GET /sessions -> never exposes secret_hash
        r_list = client.get("/api/v1/auth/sessions", headers={"Cookie": f"mmm_session={tok}"})
        assert r_list.status_code == 200
        assert "secret_hash" not in r_list.text
        assert len(r_list.json()["data"]) == 2

        # DELETE session without CSRF -> 403
        r_csrf_fail = client.delete(
            f"/api/v1/auth/sessions/{sid_other}",
            headers={**ORIGIN_HDR, "Cookie": f"mmm_session={tok}; mmm_csrf={csrf_tok}"},
        )
        assert r_csrf_fail.status_code == 403
        assert r_csrf_fail.json()["error"]["code"] == "CSRF_VALIDATION_FAILED"

        # DELETE cross-user/missing session -> 404
        r_404 = client.delete(
            f"/api/v1/auth/sessions/{uuid4()}",
            headers={
                **ORIGIN_HDR,
                "X-CSRF-Token": csrf_tok,
                "Cookie": f"mmm_session={tok}; mmm_csrf={csrf_tok}",
            },
        )
        assert r_404.status_code == 404

        # DELETE current session -> 200 + clears cookies
        r_del_cur = client.delete(
            f"/api/v1/auth/sessions/{sid_cur}",
            headers={
                **ORIGIN_HDR,
                "X-CSRF-Token": csrf_tok,
                "Cookie": f"mmm_session={tok}; mmm_csrf={csrf_tok}",
            },
        )
        assert r_del_cur.status_code == 200
        assert any("Max-Age=0" in c for c in r_del_cur.headers.get_list("set-cookie"))

        # POST /logout without session cookie -> idempotent 200 with Origin
        r_repeat = client.post("/api/v1/auth/logout", headers=ORIGIN_HDR)
        assert r_repeat.status_code == 200
        assert r_repeat.json()["data"] == {"logged_out": True}

        # POST /logout-all with valid CSRF -> 200 revoked_count=2 + clears cookies
        r_all = client.post(
            "/api/v1/auth/logout-all",
            headers={
                **ORIGIN_HDR,
                "X-CSRF-Token": csrf_tok,
                "Cookie": f"mmm_session={tok}; mmm_csrf={csrf_tok}",
            },
        )
        assert r_all.status_code == 200
        assert r_all.json()["data"] == {"revoked_count": 2}
        assert any("Max-Age=0" in c for c in r_all.headers.get_list("set-cookie"))


def test_forgot_and_reset_password_anti_enumeration_and_cookie_clear() -> None:
    calls = {"send_flag": True}
    tok, _ = generate_opaque_token()

    def handler(sql: str, _p: dict[str, Any], _calls: Any) -> _FakeResult:
        if "issue_password_reset_challenge" in sql:
            return _FakeResult(scalar=calls["send_flag"])
        if "complete_password_reset" in sql:
            return _FakeResult(scalar=True)
        raise AssertionError(sql)

    client, _, _, sink = _make_client(handler)
    with client:
        r1 = client.post(
            "/api/v1/auth/password/forgot",
            json={"email": "active@example.test"},
            headers=ORIGIN_HDR,
        )
        calls["send_flag"] = False
        r2 = client.post(
            "/api/v1/auth/password/forgot",
            json={"email": "unknown@example.test"},
            headers=ORIGIN_HDR,
        )
        assert r1.status_code == 202 and r2.status_code == 202
        assert r1.json()["data"] == r2.json()["data"]
        assert len(sink.messages) == 1
        assert sink.messages[0].kind == "password_reset"
        assert sink.messages[0].raw_token not in r1.text

        # Reset password -> 200 + clears cookies.
        r_reset = client.post(
            "/api/v1/auth/password/reset",
            json={"token": tok, "new_password": "BrandNewStrongPassword!2026"},
            headers=ORIGIN_HDR,
        )
        assert r_reset.status_code == 200
        assert r_reset.json()["data"] == {"message": "Password updated."}
        assert any("Max-Age=0" in c for c in r_reset.headers.get_list("set-cookie"))


def _make_pg_deadlock_error() -> OperationalError:
    class _FakePgOrig(Exception):
        sqlstate = "40P01"

    return OperationalError("SELECT", {}, _FakePgOrig("deadlock detected"))


def _make_auth_error(message: str) -> OperationalError:
    return OperationalError("SELECT", {}, Exception(message))


def test_login_rollback_when_create_session_fails_after_old_revoke() -> None:
    fast_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    pw_hash = fast_hasher.hash("ValidPassphrase!2026")
    uid = uuid4()
    now = datetime.now(UTC)
    old_token, _ = generate_opaque_token()
    order: list[str] = []

    def handler(sql: str, _p: dict[str, Any], _calls: Any) -> _FakeResult:
        if "lookup_login_credential" in sql:
            return _FakeResult(rows=[(uid, pw_hash, "ACTIVE", now, 1)])
        if "revoke_user_session" in sql:
            order.append("revoke")
            return _FakeResult(scalar=True)
        if "create_user_session" in sql:
            order.append("create_fail")
            raise _make_auth_error("AUTH_INVALID_CREDENTIALS")
        raise AssertionError(sql)

    client, session, _, _ = _make_client(handler)
    with client:
        res = client.post(
            "/api/v1/auth/login",
            json={"email": "u@example.test", "password": "ValidPassphrase!2026"},
            headers={**ORIGIN_HDR, "Cookie": f"mmm_session={old_token}"},
        )
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"
    assert order == ["revoke", "create_fail"]
    assert not res.headers.get_list("set-cookie")
    assert session.commits == 0
    assert session.rollbacks >= 2  # 1 pre-Argon2id + 1 rollback after create_user_session failure


def test_login_with_expired_or_already_revoked_old_cookie_succeeds() -> None:
    fast_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    pw_hash = fast_hasher.hash("ValidPassphrase!2026")
    uid = uuid4()
    sid = uuid4()
    now = datetime.now(UTC)
    old_token, _ = generate_opaque_token()

    def handler(sql: str, _p: dict[str, Any], _calls: Any) -> _FakeResult:
        if "lookup_login_credential" in sql:
            return _FakeResult(rows=[(uid, pw_hash, "ACTIVE", now, 1)])
        if "revoke_user_session" in sql:
            return _FakeResult(scalar=False)  # missing / expired / already revoked
        if "create_user_session" in sql:
            return _FakeResult(rows=[(sid, uid)])
        raise AssertionError(sql)

    client, session, _, _ = _make_client(handler)
    with client:
        res = client.post(
            "/api/v1/auth/login",
            json={"email": "u@example.test", "password": "ValidPassphrase!2026"},
            headers={**ORIGIN_HDR, "Cookie": f"mmm_session={old_token}"},
        )
    assert res.status_code == 200
    assert len(res.headers.get_list("set-cookie")) == 2
    assert session.commits == 1


def test_login_and_revoke_retry_bounded_on_deadlock_40p01() -> None:
    fast_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    pw_hash = fast_hasher.hash("ValidPassphrase!2026")
    uid = uuid4()
    sid = uuid4()
    sid_other = uuid4()
    now = datetime.now(UTC)
    tok, _ = generate_opaque_token()
    csrf_tok, _ = generate_opaque_token()

    # 1. Login retries once on 40P01 and succeeds on attempt 2.
    login_attempts = {"n": 0}

    def login_handler(sql: str, _p: dict[str, Any], _calls: Any) -> _FakeResult:
        if "lookup_login_credential" in sql:
            return _FakeResult(rows=[(uid, pw_hash, "ACTIVE", now, 1)])
        if "revoke_user_session" in sql:
            login_attempts["n"] += 1
            if login_attempts["n"] == 1:
                raise _make_pg_deadlock_error()
            return _FakeResult(scalar=True)
        if "create_user_session" in sql:
            return _FakeResult(rows=[(sid, uid)])
        raise AssertionError(sql)

    c1, _, _, _ = _make_client(login_handler)
    with c1:
        r1 = c1.post(
            "/api/v1/auth/login",
            json={"email": "u@example.test", "password": "ValidPassphrase!2026"},
            headers={**ORIGIN_HDR, "Cookie": f"mmm_session={tok}"},
        )
    assert r1.status_code == 200
    assert login_attempts["n"] == 2

    # 2. Revoke retries up to 3 attempts on persistent 40P01 and fails closed (500).
    rev_attempts = {"n": 0}

    def rev_handler(sql: str, _p: dict[str, Any], _calls: Any) -> _FakeResult:
        if "list_user_sessions" in sql:
            return _FakeResult(rows=[(sid, True), (sid_other, False)])
        if "revoke_user_session" in sql:
            rev_attempts["n"] += 1
            raise _make_pg_deadlock_error()
        raise AssertionError(sql)

    c2, _, _, _ = _make_client(rev_handler)
    with c2:
        r2 = c2.delete(
            f"/api/v1/auth/sessions/{sid_other}",
            headers={
                **ORIGIN_HDR,
                "X-CSRF-Token": csrf_tok,
                "Cookie": f"mmm_session={tok}; mmm_csrf={csrf_tok}",
            },
        )
    assert r2.status_code == 500
    assert rev_attempts["n"] == 3


def test_csrf_and_invalid_origin_rejected_across_mutating_endpoints() -> None:
    tok, _ = generate_opaque_token()
    csrf_tok, _ = generate_opaque_token()
    bad_origin = {"Origin": "https://evil.example"}

    def never_called(sql: str, _p: dict[str, Any], _calls: Any) -> _FakeResult:
        raise AssertionError(f"DB must not be called on CSRF/Origin failure: {sql}")

    client, _, _, _ = _make_client(never_called)
    with client:
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": "u@example.test", "password": "ValidPassphrase!2026"},
                headers=bad_origin,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/auth/logout",
                headers={**ORIGIN_HDR, "Cookie": f"mmm_session={tok}; mmm_csrf={csrf_tok}"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/auth/logout-all",
                headers={
                    **ORIGIN_HDR,
                    "X-CSRF-Token": "wrong-csrf",
                    "Cookie": f"mmm_session={tok}; mmm_csrf={csrf_tok}",
                },
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/auth/logout-all",
                headers={
                    **bad_origin,
                    "X-CSRF-Token": csrf_tok,
                    "Cookie": f"mmm_session={tok}; mmm_csrf={csrf_tok}",
                },
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/auth/password/forgot",
                json={"email": "u@example.test"},
                headers=bad_origin,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/auth/password/reset",
                json={"token": tok, "new_password": "BrandNewStrongPassword!2026"},
                headers=bad_origin,
            ).status_code
            == 403
        )


def test_expired_session_clears_stale_cookies_on_me_and_sessions() -> None:
    stale_tok, _ = generate_opaque_token()

    def expired_handler(sql: str, _p: dict[str, Any], _calls: Any) -> _FakeResult:
        if "resolve_user_session" in sql or "list_user_sessions" in sql:
            raise _make_auth_error("AUTH_SESSION_EXPIRED")
        raise AssertionError(sql)

    client, _, _, _ = _make_client(expired_handler)
    with client:
        r_me = client.get("/api/v1/auth/me", headers={"Cookie": f"mmm_session={stale_tok}"})
        assert r_me.status_code == 401
        assert any("Max-Age=0" in c for c in r_me.headers.get_list("set-cookie"))

        r_sess = client.get("/api/v1/auth/sessions", headers={"Cookie": f"mmm_session={stale_tok}"})
        assert r_sess.status_code == 401
        assert any("Max-Age=0" in c for c in r_sess.headers.get_list("set-cookie"))


def test_password_recovery_rate_limit_email_failure_and_reset_errors() -> None:
    class _FailingEmailSink(InMemoryEmailSink):
        def send_password_reset_email(self, *, recipient: str, raw_token: str) -> None:
            raise RuntimeError(f"SMTP down token={raw_token}")

    valid_tok, _ = generate_opaque_token()
    sink = _FailingEmailSink()

    def handler(sql: str, _p: dict[str, Any], _calls: Any) -> _FakeResult:
        if "issue_password_reset_challenge" in sql:
            return _FakeResult(scalar=True)
        if "complete_password_reset" in sql:
            raise _make_auth_error("AUTH_TOKEN_INVALID")
        raise AssertionError(sql)

    client, _, _, _ = _make_client(handler, sink=sink, challenge_limit=1, login_limit=2)
    with client:
        # Email sink failure must NOT fail generic 202 or leak token/exception message.
        r_forgot = client.post(
            "/api/v1/auth/password/forgot",
            json={"email": "u@example.test"},
            headers=ORIGIN_HDR,
        )
        assert r_forgot.status_code == 202
        assert "SMTP down" not in r_forgot.text
        assert "token=" not in r_forgot.text

        # Second forgot hits rate limit (429).
        assert (
            client.post(
                "/api/v1/auth/password/forgot",
                json={"email": "u@example.test"},
                headers=ORIGIN_HDR,
            ).status_code
            == 429
        )

        # Malformed token -> 400; weak password -> 422; DB AUTH_TOKEN_INVALID -> 400; then 429.
        r_weak = client.post(
            "/api/v1/auth/password/reset",
            json={"token": valid_tok, "new_password": "short"},
            headers=ORIGIN_HDR,
        )
        assert r_weak.status_code == 422

        r_bad_tok = client.post(
            "/api/v1/auth/password/reset",
            json={"token": "not-valid-43-char", "new_password": "ValidStrongPassword!2026"},
            headers=ORIGIN_HDR,
        )
        assert r_bad_tok.status_code == 400

        r_limit = client.post(
            "/api/v1/auth/password/reset",
            json={"token": valid_tok, "new_password": "ValidStrongPassword!2026"},
            headers=ORIGIN_HDR,
        )
        assert r_limit.status_code == 429

    # Separate client verifies DB AUTH_TOKEN_INVALID -> 400 without clearing cookies.
    c2, _, _, _ = _make_client(handler, login_limit=5)
    with c2:
        r_db_invalid = c2.post(
            "/api/v1/auth/password/reset",
            json={"token": valid_tok, "new_password": "ValidStrongPassword!2026"},
            headers=ORIGIN_HDR,
        )
        assert r_db_invalid.status_code == 400
        assert r_db_invalid.json()["error"]["code"] == "AUTH_TOKEN_INVALID"
        assert not r_db_invalid.headers.get_list("set-cookie")
