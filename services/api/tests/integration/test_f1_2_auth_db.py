"""Live disposable PostgreSQL 18.7 integration tests for F1.2 auth endpoints.

Uses the dedicated `disposable_otp_db` fixture (`0002a_email_otp`) from
`conftest.py` (never touches `make_my_marriage_dev`). Exercises FastAPI ->
`mmm_auth_app` -> 0001/0002a RPCs end to end.
"""

import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.auth_config import AuthSettings
from app.core.config import Settings
from app.core.database import get_auth_db_session
from app.core.email import InMemoryEmailSink
from app.core.security import PasswordService, decode_and_hash_opaque_token
from app.main import create_app
from tests.integration.conftest import DisposableDB

ORIGIN_HDR = {"Origin": "http://localhost:3000"}


def _assert_disposable_target(db: DisposableDB) -> None:
    with db.admin_engine.connect() as conn:
        cur_db = conn.execute(text("SELECT current_database()")).scalar_one()
    assert cur_db == db.db_name
    assert cur_db != "make_my_marriage_dev"


def _build_client(
    db: DisposableDB,
    sink: InMemoryEmailSink,
    *,
    session_cls: type[Session] = Session,
) -> TestClient:
    fast_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    settings = Settings(
        _env_file=None,
        app_env="test",
        web_origin="http://localhost:3000",
        cookie_secure=False,
        login_rate_limit_max=50,
        challenge_rate_limit_max=50,
    )
    app = create_app(
        settings_provider=lambda: settings,
        auth_settings_provider=lambda: AuthSettings(_env_file=None, db_password=None),
        password_service_factory=lambda: PasswordService(hasher=fast_hasher),
        email_sender_factory=lambda _s: sink,
    )
    session_factory = sessionmaker(
        bind=db.auth_engine,
        class_=session_cls,
        autoflush=False,
        expire_on_commit=False,
    )

    def override_auth_session() -> Any:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_auth_db_session] = override_auth_session
    return TestClient(app, raise_server_exceptions=False)


def _register_and_verify(
    client: TestClient, sink: InMemoryEmailSink, email: str, password: str
) -> None:
    before = len(sink.messages)
    r_reg = client.post(
        "/api/v1/auth/register",
        json={"display_name": "F1.2 Tester", "email": email, "password": password},
        headers=ORIGIN_HDR,
    )
    assert r_reg.status_code == 202
    assert len(sink.messages) == before + 1
    token = sink.messages[-1].raw_token
    r_ver = client.post("/api/v1/auth/email/verify", json={"token": token}, headers=ORIGIN_HDR)
    assert r_ver.status_code == 200


def test_f1_2_login_rotation_me_sessions_cross_user_and_logout_all_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email_a = f"f12-a-{secrets.token_hex(4)}@example.test"
    email_b = f"f12-b-{secrets.token_hex(4)}@example.test"
    password = "SyntheticLoginPass!2026"

    with (
        _build_client(disposable_otp_db, sink) as client_a,
        _build_client(disposable_otp_db, sink) as client_b,
    ):
        _register_and_verify(client_a, sink, email_a, password)
        _register_and_verify(client_b, sink, email_b, password)

        # User A login #1 -> session A1
        r_a1 = client_a.post(
            "/api/v1/auth/login",
            json={"email": email_a, "password": password},
            headers=ORIGIN_HDR,
        )
        assert r_a1.status_code == 200
        tok_a1 = client_a.cookies["mmm_session"]

        # Re-login on same client rotates session (revokes A1, issues A2)
        r_a2 = client_a.post(
            "/api/v1/auth/login",
            json={"email": email_a, "password": password},
            headers=ORIGIN_HDR,
        )
        assert r_a2.status_code == 200
        tok_a2 = client_a.cookies["mmm_session"]
        csrf_a2 = client_a.cookies["mmm_csrf"]
        assert tok_a2 != tok_a1

        # Old token A1 MUST fail /me (replayed/revoked session denied)
        r_old_me = client_a.get("/api/v1/auth/me", headers={"Cookie": f"mmm_session={tok_a1}"})
        assert r_old_me.status_code == 401

        # User B logs in -> session B1
        r_b1 = client_b.post(
            "/api/v1/auth/login",
            json={"email": email_b, "password": password},
            headers=ORIGIN_HDR,
        )
        assert r_b1.status_code == 200
        b_session_id = client_b.get("/api/v1/auth/me").json()["data"]["session_id"]

        # User A cannot revoke User B's session -> 404.
        # Pass A2 cookies explicitly because the 401 probe on tok_a1 cleared client_a's cookie jar.
        a2_headers = {
            **ORIGIN_HDR,
            "X-CSRF-Token": csrf_a2,
            "Cookie": f"mmm_session={tok_a2}; mmm_csrf={csrf_a2}",
        }
        r_cross = client_a.delete(
            f"/api/v1/auth/sessions/{b_session_id}",
            headers=a2_headers,
        )
        assert r_cross.status_code == 404

        # User A logout-all invalidates current session A2
        r_all = client_a.post(
            "/api/v1/auth/logout-all",
            headers=a2_headers,
        )
        assert r_all.status_code == 200
        assert r_all.json()["data"]["revoked_count"] >= 1
        assert (
            client_a.get("/api/v1/auth/me", headers={"Cookie": f"mmm_session={tok_a2}"}).status_code
            == 401
        )

        # User B's session remains unaffected
        assert client_b.get("/api/v1/auth/me").status_code == 200


def test_f1_2_idle_and_absolute_expiry_live_db(disposable_otp_db: DisposableDB) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"f12-exp-{secrets.token_hex(4)}@example.test"
    password = "SyntheticExpiryPass!2026"

    with _build_client(disposable_otp_db, sink) as client:
        _register_and_verify(client, sink, email, password)
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": password},
                headers=ORIGIN_HDR,
            ).status_code
            == 200
        )
        digest = decode_and_hash_opaque_token(
            client.cookies["mmm_session"], error_code="AUTH_SESSION_EXPIRED"
        )

        # Expire idle window.
        with disposable_otp_db.admin_engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE mmm.user_sessions "
                    "   SET idle_expires_at = clock_timestamp() - interval '1 minute' "
                    " WHERE secret_hash = :d"
                ),
                {"d": digest},
            )
        assert client.get("/api/v1/auth/me").status_code == 401

        # New session -> expire absolute window.
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": password},
                headers=ORIGIN_HDR,
            ).status_code
            == 200
        )
        digest2 = decode_and_hash_opaque_token(
            client.cookies["mmm_session"], error_code="AUTH_SESSION_EXPIRED"
        )
        with disposable_otp_db.admin_engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE mmm.user_sessions "
                    "   SET created_at = clock_timestamp() - interval '8 days', "
                    "       idle_expires_at = clock_timestamp() - interval '1 day', "
                    "       absolute_expires_at = clock_timestamp() - interval '1 minute' "
                    " WHERE secret_hash = :d"
                ),
                {"d": digest2},
            )
        assert client.get("/api/v1/auth/me").status_code == 401


def test_f1_2_password_reset_revokes_sessions_bumps_version_and_blocks_all_non_active_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email_active = f"f12-rst-{secrets.token_hex(4)}@example.test"
    email_pending = f"f12-pend-{secrets.token_hex(4)}@example.test"
    old_pw = "OldSyntheticPassword!2026"
    new_pw = "NewSyntheticPassword!2026"

    with _build_client(disposable_otp_db, sink) as client:
        _register_and_verify(client, sink, email_active, old_pw)

        # 1. PENDING_EMAIL: login 401, forgot 202 with 0 emails sent.
        sink_before = len(sink.messages)
        client.post(
            "/api/v1/auth/register",
            json={"display_name": "Pending", "email": email_pending, "password": old_pw},
            headers=ORIGIN_HDR,
        )
        assert len(sink.messages) == sink_before + 1
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": email_pending, "password": old_pw},
                headers=ORIGIN_HDR,
            ).status_code
            == 401
        )
        reset_before = len(sink.messages)
        r_pend_forgot = client.post(
            "/api/v1/auth/password/forgot", json={"email": email_pending}, headers=ORIGIN_HDR
        )
        assert r_pend_forgot.status_code == 202
        assert len(sink.messages) == reset_before

        # 2. SUSPENDED, LOCKED, DEACTIVATED: forgot sends 0 emails AND pre-issued token is rejected.
        for status in ("SUSPENDED", "LOCKED", "DEACTIVATED"):
            em = f"f12-{status.lower()}-{secrets.token_hex(4)}@example.test"
            _register_and_verify(client, sink, em, old_pw)
            before_tok = len(sink.messages)
            assert (
                client.post(
                    "/api/v1/auth/password/forgot", json={"email": em}, headers=ORIGIN_HDR
                ).status_code
                == 202
            )
            assert len(sink.messages) == before_tok + 1
            issued_token = sink.messages[-1].raw_token

            with disposable_otp_db.admin_engine.begin() as conn:
                conn.execute(
                    text("UPDATE mmm.users SET account_status = :s WHERE normalized_email = :e"),
                    {"s": status, "e": em.lower()},
                )

            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"email": em, "password": old_pw},
                    headers=ORIGIN_HDR,
                ).status_code
                == 401
            )
            before_blocked_forgot = len(sink.messages)
            assert (
                client.post(
                    "/api/v1/auth/password/forgot", json={"email": em}, headers=ORIGIN_HDR
                ).status_code
                == 202
            )
            assert len(sink.messages) == before_blocked_forgot

            r_blocked_rst = client.post(
                "/api/v1/auth/password/reset",
                json={"token": issued_token, "new_password": new_pw},
                headers=ORIGIN_HDR,
            )
            assert r_blocked_rst.status_code == 400
            assert r_blocked_rst.json()["error"]["code"] == "AUTH_TOKEN_INVALID"

            with disposable_otp_db.admin_engine.connect() as conn:
                cur_status, cur_ver = conn.execute(
                    text(
                        "SELECT account_status, credential_version "
                        "FROM mmm.users WHERE normalized_email = :e"
                    ),
                    {"e": em.lower()},
                ).one()
                assert cur_status == status
                assert cur_ver == 1

        # 3. ACTIVE user: consume token, revoke session, bump version, block replay.
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": email_active, "password": old_pw},
                headers=ORIGIN_HDR,
            ).status_code
            == 200
        )
        old_session = client.cookies["mmm_session"]

        reset_active_before = len(sink.messages)
        r_forgot = client.post(
            "/api/v1/auth/password/forgot", json={"email": email_active}, headers=ORIGIN_HDR
        )
        assert r_forgot.status_code == 202
        assert len(sink.messages) == reset_active_before + 1
        reset_token = sink.messages[-1].raw_token

        r_rst = client.post(
            "/api/v1/auth/password/reset",
            json={"token": reset_token, "new_password": new_pw},
            headers=ORIGIN_HDR,
        )
        assert r_rst.status_code == 200
        assert (
            client.get(
                "/api/v1/auth/me", headers={"Cookie": f"mmm_session={old_session}"}
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/v1/auth/password/reset",
                json={"token": reset_token, "new_password": new_pw},
                headers=ORIGIN_HDR,
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": email_active, "password": old_pw},
                headers=ORIGIN_HDR,
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": email_active, "password": new_pw},
                headers=ORIGIN_HDR,
            ).status_code
            == 200
        )

        with disposable_otp_db.admin_engine.connect() as conn:
            cred_ver = conn.execute(
                text("SELECT credential_version FROM mmm.users WHERE normalized_email = :e"),
                {"e": email_active.lower()},
            ).scalar_one()
            assert cred_ver == 2


def test_f1_2_reset_cooldown_60s_and_expiry_30m_live_db(disposable_otp_db: DisposableDB) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"f12-cool-{secrets.token_hex(4)}@example.test"
    password = "SyntheticCooldownPass!2026"

    with _build_client(disposable_otp_db, sink) as client:
        _register_and_verify(client, sink, email, password)
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": password},
                headers=ORIGIN_HDR,
            ).status_code
            == 200
        )
        live_sess = client.cookies["mmm_session"]

        # Issue reset token #1.
        before = len(sink.messages)
        assert (
            client.post(
                "/api/v1/auth/password/forgot", json={"email": email}, headers=ORIGIN_HDR
            ).status_code
            == 202
        )
        assert len(sink.messages) == before + 1
        tok1 = sink.messages[-1].raw_token
        d1 = decode_and_hash_opaque_token(tok1)

        # Immediate resend hits 60s DB cooldown -> 202, 0 extra emails.
        assert (
            client.post(
                "/api/v1/auth/password/forgot", json={"email": email}, headers=ORIGIN_HDR
            ).status_code
            == 202
        )
        assert len(sink.messages) == before + 1

        # Backdate token #1 past 60s cooldown (keeping expires_at > created_at).
        with disposable_otp_db.admin_engine.begin() as conn:
            updated = conn.execute(
                text(
                    "UPDATE mmm.password_reset_challenges "
                    "   SET created_at = clock_timestamp() - interval '2 minutes', "
                    "       expires_at = clock_timestamp() + interval '28 minutes' "
                    " WHERE token_hash = :d"
                ),
                {"d": d1},
            ).rowcount
            assert updated == 1

        # Resend #2 succeeds -> revokes token #1 and issues token #2.
        assert (
            client.post(
                "/api/v1/auth/password/forgot", json={"email": email}, headers=ORIGIN_HDR
            ).status_code
            == 202
        )
        assert len(sink.messages) == before + 2
        tok2 = sink.messages[-1].raw_token
        assert tok2 != tok1
        d2 = decode_and_hash_opaque_token(tok2)

        assert (
            client.post(
                "/api/v1/auth/password/reset",
                json={"token": tok1, "new_password": "NewPasswordCool!2026"},
                headers=ORIGIN_HDR,
            ).status_code
            == 400
        )

        # Expire token #2 past 30m TTL.
        with disposable_otp_db.admin_engine.begin() as conn:
            updated2 = conn.execute(
                text(
                    "UPDATE mmm.password_reset_challenges "
                    "   SET created_at = clock_timestamp() - interval '31 minutes', "
                    "       expires_at = clock_timestamp() - interval '1 minute' "
                    " WHERE token_hash = :d"
                ),
                {"d": d2},
            ).rowcount
            assert updated2 == 1

        assert (
            client.post(
                "/api/v1/auth/password/reset",
                json={"token": tok2, "new_password": "NewPasswordCool!2026"},
                headers=ORIGIN_HDR,
            ).status_code
            == 400
        )
        # Session remains valid and credential_version unchanged.
        assert (
            client.get(
                "/api/v1/auth/me", headers={"Cookie": f"mmm_session={live_sess}"}
            ).status_code
            == 200
        )
        with disposable_otp_db.admin_engine.connect() as conn:
            ver = conn.execute(
                text("SELECT credential_version FROM mmm.users WHERE normalized_email = :e"),
                {"e": email.lower()},
            ).scalar_one()
            assert ver == 1


def test_f1_2_login_rollback_preserves_old_session_on_commit_failure_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"f12-rb-{secrets.token_hex(4)}@example.test"
    password = "SyntheticRollbackPass!2026"

    with _build_client(disposable_otp_db, sink) as normal_client:
        _register_and_verify(normal_client, sink, email, password)
        assert (
            normal_client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": password},
                headers=ORIGIN_HDR,
            ).status_code
            == 200
        )
        old_token = normal_client.cookies["mmm_session"]
        old_digest = decode_and_hash_opaque_token(old_token, error_code="AUTH_SESSION_EXPIRED")

    class _FailOnCommitSession(Session):
        def commit(self) -> None:
            raise SQLAlchemyError("simulated post-revoke/create failure before commit")

    with _build_client(disposable_otp_db, sink, session_cls=_FailOnCommitSession) as failing_client:
        r_fail = failing_client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
            headers={**ORIGIN_HDR, "Cookie": f"mmm_session={old_token}"},
        )
        assert r_fail.status_code == 500
        assert r_fail.json()["error"]["code"] == "INTERNAL_ERROR"
        assert not r_fail.headers.get_list("set-cookie")

    # Old session MUST remain unrevoked and usable; total session count for user stays 1.
    with disposable_otp_db.admin_engine.connect() as conn:
        revoked_at = conn.execute(
            text("SELECT revoked_at FROM mmm.user_sessions WHERE secret_hash = :d"),
            {"d": old_digest},
        ).scalar_one()
        assert revoked_at is None
        total_sessions = conn.execute(
            text(
                "SELECT COUNT(*) FROM mmm.user_sessions s "
                "JOIN mmm.users u ON u.id = s.user_id "
                "WHERE u.normalized_email = :e"
            ),
            {"e": email.lower()},
        ).scalar_one()
        assert total_sessions == 1

    with _build_client(disposable_otp_db, sink) as verify_client:
        assert (
            verify_client.get(
                "/api/v1/auth/me", headers={"Cookie": f"mmm_session={old_token}"}
            ).status_code
            == 200
        )


def test_f1_2_concurrent_double_password_reset_live_db(disposable_otp_db: DisposableDB) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"f12-c-rst-{secrets.token_hex(4)}@example.test"
    old_pw = "OldConcurrentPass!2026"
    new_pw = "NewConcurrentPass!2026"

    with _build_client(disposable_otp_db, sink) as setup_client:
        _register_and_verify(setup_client, sink, email, old_pw)
        assert (
            setup_client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": old_pw},
                headers=ORIGIN_HDR,
            ).status_code
            == 200
        )
        live_sess = setup_client.cookies["mmm_session"]
        assert (
            setup_client.post(
                "/api/v1/auth/password/forgot", json={"email": email}, headers=ORIGIN_HDR
            ).status_code
            == 202
        )
        reset_token = sink.messages[-1].raw_token

    barrier = threading.Barrier(2)

    def _submit_reset() -> int:
        with _build_client(disposable_otp_db, sink) as c:
            barrier.wait(timeout=10)
            r = c.post(
                "/api/v1/auth/password/reset",
                json={"token": reset_token, "new_password": new_pw},
                headers=ORIGIN_HDR,
            )
            return r.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(list(pool.map(lambda _i: _submit_reset(), range(2))))

    assert statuses == [200, 400]

    with disposable_otp_db.admin_engine.connect() as conn:
        ver, live_count = conn.execute(
            text(
                "SELECT u.credential_version, "
                "       (SELECT COUNT(*) FROM mmm.user_sessions s "
                "         WHERE s.user_id = u.id AND s.revoked_at IS NULL) "
                "  FROM mmm.users u WHERE u.normalized_email = :e"
            ),
            {"e": email.lower()},
        ).one()
        assert ver == 2
        assert live_count == 0

    with _build_client(disposable_otp_db, sink) as check_client:
        assert (
            check_client.get(
                "/api/v1/auth/me", headers={"Cookie": f"mmm_session={live_sess}"}
            ).status_code
            == 401
        )


def test_f1_2_concurrent_logout_all_vs_me_live_db(disposable_otp_db: DisposableDB) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"f12-c-lout-{secrets.token_hex(4)}@example.test"
    password = "ConcurrentLogoutPass!2026"

    with _build_client(disposable_otp_db, sink) as setup_client:
        _register_and_verify(setup_client, sink, email, password)
        assert (
            setup_client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": password},
                headers=ORIGIN_HDR,
            ).status_code
            == 200
        )
        sess_tok = setup_client.cookies["mmm_session"]
        csrf_tok = setup_client.cookies["mmm_csrf"]

    barrier = threading.Barrier(2)

    def _run_logout_all() -> int:
        with _build_client(disposable_otp_db, sink) as c:
            barrier.wait(timeout=10)
            return c.post(
                "/api/v1/auth/logout-all",
                headers={
                    **ORIGIN_HDR,
                    "X-CSRF-Token": csrf_tok,
                    "Cookie": f"mmm_session={sess_tok}; mmm_csrf={csrf_tok}",
                },
            ).status_code

    def _run_me() -> int:
        with _build_client(disposable_otp_db, sink) as c:
            barrier.wait(timeout=10)
            return c.get(
                "/api/v1/auth/me", headers={"Cookie": f"mmm_session={sess_tok}"}
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_out = pool.submit(_run_logout_all)
        f_me = pool.submit(_run_me)
        out_status = f_out.result(timeout=15)
        me_status = f_me.result(timeout=15)

    assert out_status == 200
    assert me_status in {200, 401}

    with _build_client(disposable_otp_db, sink) as check_client:
        assert (
            check_client.get(
                "/api/v1/auth/me", headers={"Cookie": f"mmm_session={sess_tok}"}
            ).status_code
            == 401
        )


def test_f1_2_concurrent_login_vs_password_reset_live_db(disposable_otp_db: DisposableDB) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"f12-c-lvr-{secrets.token_hex(4)}@example.test"
    old_pw = "OldRacePassword!2026"
    new_pw = "NewRacePassword!2026"

    with _build_client(disposable_otp_db, sink) as setup_client:
        _register_and_verify(setup_client, sink, email, old_pw)
        assert (
            setup_client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": old_pw},
                headers=ORIGIN_HDR,
            ).status_code
            == 200
        )
        assert (
            setup_client.post(
                "/api/v1/auth/password/forgot", json={"email": email}, headers=ORIGIN_HDR
            ).status_code
            == 202
        )
        reset_token = sink.messages[-1].raw_token

    barrier = threading.Barrier(2)

    def _run_login() -> tuple[int, str | None]:
        with _build_client(disposable_otp_db, sink) as c:
            barrier.wait(timeout=10)
            r = c.post(
                "/api/v1/auth/login",
                json={"email": email, "password": old_pw},
                headers=ORIGIN_HDR,
            )
            tok = c.cookies.get("mmm_session") if r.status_code == 200 else None
            return r.status_code, tok

    def _run_reset() -> int:
        with _build_client(disposable_otp_db, sink) as c:
            barrier.wait(timeout=10)
            return c.post(
                "/api/v1/auth/password/reset",
                json={"token": reset_token, "new_password": new_pw},
                headers=ORIGIN_HDR,
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_login = pool.submit(_run_login)
        f_reset = pool.submit(_run_reset)
        login_status, issued_tok = f_login.result(timeout=15)
        reset_status = f_reset.result(timeout=15)

    assert reset_status == 200
    assert login_status in {200, 401}

    # Post-race invariant: credential_version == 2 and ZERO live sessions remain.
    with disposable_otp_db.admin_engine.connect() as conn:
        ver, live_count = conn.execute(
            text(
                "SELECT u.credential_version, "
                "       (SELECT COUNT(*) FROM mmm.user_sessions s "
                "         WHERE s.user_id = u.id AND s.revoked_at IS NULL) "
                "  FROM mmm.users u WHERE u.normalized_email = :e"
            ),
            {"e": email.lower()},
        ).one()
        assert ver == 2
        assert live_count == 0

    if issued_tok is not None:
        with _build_client(disposable_otp_db, sink) as check_client:
            assert (
                check_client.get(
                    "/api/v1/auth/me", headers={"Cookie": f"mmm_session={issued_tok}"}
                ).status_code
                == 401
            )
