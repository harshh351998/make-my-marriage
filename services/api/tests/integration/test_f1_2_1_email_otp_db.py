"""Live disposable PostgreSQL 18.7 integration tests for F1.2.1 email OTP (0002a).

Uses the dedicated `disposable_otp_db` fixture (`0002a_email_otp`) from
`conftest.py` (never touches `make_my_marriage_dev` or the frozen M1
`disposable_db` fixture). All tests verify FastAPI -> `mmm_auth_app` ->
0001/0002a SECURITY DEFINER RPCs end to end.
"""

import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.core.auth_config import AuthSettings
from app.core.config import Settings
from app.core.database import get_auth_db_session
from app.core.email import InMemoryEmailSink
from app.core.security import OtpHmacService, PasswordService, decode_and_hash_opaque_token
from app.main import create_app
from tests.integration.conftest import DisposableDB

ORIGIN_HDR = {"Origin": "http://localhost:3000"}
_TEST_HMAC_KEY = b"f121-disposable-pg-test-otp-hmac-key-32b"

_F121_OTP_RPCS = (
    "mmm.register_pending_user_with_link_and_otp("
    "uuid, uuid, varchar, varchar, varchar, text, bytea, bytea)",
    "mmm.lock_pending_user_for_resend(varchar)",
    "mmm.issue_email_verification_bundle(uuid, bytea, uuid, bytea)",
    "mmm.complete_email_verification_and_revoke_otps(bytea)",
    "mmm.get_live_email_otp_for_verify(varchar)",
    "mmm.verify_email_otp_attempt(uuid, uuid, bytea)",
)


def _assert_disposable_target(db: DisposableDB) -> None:
    with db.admin_engine.connect() as conn:
        cur_db = conn.execute(text("SELECT current_database()")).scalar_one()
    assert cur_db == db.db_name
    assert cur_db != "make_my_marriage_dev"


def _synthetic_passphrase() -> str:
    return f"Synthetic-{secrets.token_hex(8)}!Aa1"


def _build_otp_client(
    db: DisposableDB,
    sink: InMemoryEmailSink,
    *,
    otp_verify_limit: int = 50,
    challenge_limit: int = 50,
) -> TestClient:
    fast_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    hmac_service = OtpHmacService(_TEST_HMAC_KEY)
    settings = Settings(
        _env_file=None,
        app_env="test",
        web_origin="http://localhost:3000",
        otp_verify_rate_limit_max=otp_verify_limit,
        challenge_rate_limit_max=challenge_limit,
    )
    app = create_app(
        settings_provider=lambda: settings,
        auth_settings_provider=lambda: AuthSettings(_env_file=None, db_password=None),
        password_service_factory=lambda: PasswordService(hasher=fast_hasher),
        email_sender_factory=lambda _s: sink,
        otp_hmac_service_factory=lambda _s: hmac_service,
    )
    session_factory = sessionmaker(
        bind=db.auth_engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )

    def override_auth_session() -> Any:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_auth_db_session] = override_auth_session
    return TestClient(app, raise_server_exceptions=False)


def _wrong_otp(real_otp: str) -> str:
    return "000000" if real_otp != "000000" else "999999"


def test_01_f1_2_1_catalog_owners_search_path_and_acl_denials_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    with disposable_otp_db.admin_engine.connect() as conn:
        alembic_ver = conn.execute(text("SELECT version_num FROM mmm.alembic_version")).scalar_one()
        assert alembic_ver == "0002a_email_otp"

        # Table exists with partial live index.
        idx_exists = conn.execute(
            text(
                "SELECT EXISTS ("
                "  SELECT 1 FROM pg_indexes "
                "   WHERE schemaname = 'mmm' "
                "     AND tablename = 'email_otp_challenges' "
                "     AND indexname = 'ix_email_otp_user_live'"
                ")"
            )
        ).scalar_one()
        assert idx_exists is True

        # Verify owner, SECURITY DEFINER, search_path, and EXECUTE ACLs for all 6 RPCs.
        for sig in _F121_OTP_RPCS:
            owner, secdef, proconfig = conn.execute(
                text(
                    "SELECT pg_get_userbyid(p.proowner), p.prosecdef, p.proconfig "
                    "  FROM pg_proc p "
                    " WHERE p.oid = to_regprocedure(:sig)"
                ),
                {"sig": sig},
            ).one()
            assert owner == "mmm_auth_executor", sig
            assert secdef is True, sig
            assert proconfig is not None, sig
            assert any(entry == "search_path=pg_catalog, mmm, pg_temp" for entry in proconfig), (
                sig,
                proconfig,
            )

            auth_exec = conn.execute(
                text("SELECT has_function_privilege('mmm_auth_app', :sig, 'EXECUTE')"),
                {"sig": sig},
            ).scalar_one()
            app_exec = conn.execute(
                text("SELECT has_function_privilege('mmm_app', :sig, 'EXECUTE')"),
                {"sig": sig},
            ).scalar_one()
            public_exec = conn.execute(
                text(
                    "SELECT EXISTS ("
                    "  SELECT 1 FROM pg_proc p, aclexplode(COALESCE(p.proacl, "
                    "    acldefault('f', p.proowner))) a "
                    "   WHERE p.oid = to_regprocedure(:sig) "
                    "     AND a.grantee = 0 AND a.privilege_type = 'EXECUTE'"
                    ")"
                ),
                {"sig": sig},
            ).scalar_one()
            assert auth_exec is True, sig
            assert app_exec is False, sig
            assert public_exec is False, sig

        # Verify zero direct table grants on mmm.email_otp_challenges for runtime/PUBLIC.
        for role in ("mmm_app", "mmm_auth_app"):
            for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                allowed = conn.execute(
                    text("SELECT has_table_privilege(:r, 'mmm.email_otp_challenges', :p)"),
                    {"r": role, "p": priv},
                ).scalar_one()
                assert allowed is False, (role, priv)

        public_table_priv = conn.execute(
            text(
                "SELECT EXISTS ("
                "  SELECT 1 FROM pg_class c "
                "  JOIN pg_namespace n ON n.oid = c.relnamespace, "
                "  aclexplode(COALESCE(c.relacl, acldefault('r', c.relowner))) a "
                "   WHERE n.nspname = 'mmm' AND c.relname = 'email_otp_challenges' "
                "     AND a.grantee = 0"
                ")"
            )
        ).scalar_one()
        assert public_table_priv is False


def test_02_f1_2_1_otp_happy_path_revokes_sibling_link_and_rejects_replay_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"otp-ok-{secrets.token_hex(4)}@example.test"

    with _build_otp_client(disposable_otp_db, sink) as client:
        r_reg = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "OTP Happy Tester",
                "email": email,
                "password": _synthetic_passphrase(),
            },
            headers=ORIGIN_HDR,
        )
        assert r_reg.status_code == 202
        assert len(sink.messages) == 1
        token = sink.messages[0].raw_token
        otp = sink.messages[0].raw_otp
        assert otp is not None and len(otp) == 6 and otp.isdigit()
        assert otp not in r_reg.text
        assert token not in r_reg.text

        # Verify via 6-digit OTP -> 200 ACTIVE.
        r_otp = client.post(
            "/api/v1/auth/email/verify-otp",
            json={"email": email, "otp_code": otp},
            headers=ORIGIN_HDR,
        )
        assert r_otp.status_code == 200
        assert r_otp.json()["data"] == {"account_status": "ACTIVE", "email_verified": True}

        # Replay OTP -> 400 AUTH_OTP_INVALID.
        r_otp_replay = client.post(
            "/api/v1/auth/email/verify-otp",
            json={"email": email, "otp_code": otp},
            headers=ORIGIN_HDR,
        )
        assert r_otp_replay.status_code == 400
        assert r_otp_replay.json()["error"]["code"] == "AUTH_OTP_INVALID"

        # Sibling link must already be revoked -> 400 AUTH_TOKEN_INVALID.
        r_link = client.post(
            "/api/v1/auth/email/verify",
            json={"token": token},
            headers=ORIGIN_HDR,
        )
        assert r_link.status_code == 400
        assert r_link.json()["error"]["code"] == "AUTH_TOKEN_INVALID"

    with disposable_otp_db.admin_engine.connect() as conn:
        otp_consumed, otp_revoked = conn.execute(
            text(
                "SELECT o.consumed_at, o.revoked_at "
                "  FROM mmm.email_otp_challenges o "
                "  JOIN mmm.users u ON u.id = o.user_id "
                " WHERE u.normalized_email = :e"
            ),
            {"e": email.lower()},
        ).one()
        link_consumed, link_revoked = conn.execute(
            text(
                "SELECT c.consumed_at, c.revoked_at "
                "  FROM mmm.email_verification_challenges c "
                " WHERE c.token_hash = :d"
            ),
            {"d": decode_and_hash_opaque_token(token)},
        ).one()
        assert otp_consumed is not None and otp_revoked is None
        assert link_consumed is None and link_revoked is not None


def test_03_f1_2_1_link_happy_path_revokes_sibling_otp_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"lnk-ok-{secrets.token_hex(4)}@example.test"

    with _build_otp_client(disposable_otp_db, sink) as client:
        r_reg = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "Link Happy Tester",
                "email": email,
                "password": _synthetic_passphrase(),
            },
            headers=ORIGIN_HDR,
        )
        assert r_reg.status_code == 202
        token = sink.messages[0].raw_token
        otp = sink.messages[0].raw_otp
        assert otp is not None

        # Verify via link -> 200 ACTIVE.
        r_link = client.post(
            "/api/v1/auth/email/verify",
            json={"token": token},
            headers=ORIGIN_HDR,
        )
        assert r_link.status_code == 200
        assert r_link.json()["data"] == {"account_status": "ACTIVE", "email_verified": True}

        # Sibling OTP must fail -> 400 AUTH_OTP_INVALID.
        r_otp = client.post(
            "/api/v1/auth/email/verify-otp",
            json={"email": email, "otp_code": otp},
            headers=ORIGIN_HDR,
        )
        assert r_otp.status_code == 400
        assert r_otp.json()["error"]["code"] == "AUTH_OTP_INVALID"

    with disposable_otp_db.admin_engine.connect() as conn:
        otp_consumed, otp_revoked = conn.execute(
            text(
                "SELECT o.consumed_at, o.revoked_at "
                "  FROM mmm.email_otp_challenges o "
                "  JOIN mmm.users u ON u.id = o.user_id "
                " WHERE u.normalized_email = :e"
            ),
            {"e": email.lower()},
        ).one()
        link_consumed, link_revoked = conn.execute(
            text(
                "SELECT c.consumed_at, c.revoked_at "
                "  FROM mmm.email_verification_challenges c "
                " WHERE c.token_hash = :d"
            ),
            {"d": decode_and_hash_opaque_token(token)},
        ).one()
        assert link_consumed is not None and link_revoked is None
        assert otp_consumed is None and otp_revoked is not None


def test_04_f1_2_1_wrong_otp_persists_attempts_and_fifth_failure_revokes_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"otp-lock-{secrets.token_hex(4)}@example.test"

    with _build_otp_client(disposable_otp_db, sink) as client:
        r_reg = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "Attempt Lock Tester",
                "email": email,
                "password": _synthetic_passphrase(),
            },
            headers=ORIGIN_HDR,
        )
        assert r_reg.status_code == 202
        real_otp = sink.messages[0].raw_otp
        assert real_otp is not None
        bad_otp = _wrong_otp(real_otp)

        # Attempts 1..4 must persist attempt_count while leaving challenge unrevoked.
        for expected_attempts in range(1, 5):
            r_bad = client.post(
                "/api/v1/auth/email/verify-otp",
                json={"email": email, "otp_code": bad_otp},
                headers=ORIGIN_HDR,
            )
            assert r_bad.status_code == 400
            assert r_bad.json()["error"]["code"] == "AUTH_OTP_INVALID"
            with disposable_otp_db.admin_engine.connect() as conn:
                attempts, revoked_at, status = conn.execute(
                    text(
                        "SELECT o.attempt_count, o.revoked_at, u.account_status "
                        "  FROM mmm.email_otp_challenges o "
                        "  JOIN mmm.users u ON u.id = o.user_id "
                        " WHERE u.normalized_email = :e"
                    ),
                    {"e": email.lower()},
                ).one()
                assert attempts == expected_attempts
                assert revoked_at is None
                assert status == "PENDING_EMAIL"

        # Attempt 5 must set attempt_count=5 and revoke the challenge.
        r_fifth = client.post(
            "/api/v1/auth/email/verify-otp",
            json={"email": email, "otp_code": bad_otp},
            headers=ORIGIN_HDR,
        )
        assert r_fifth.status_code == 400
        assert r_fifth.json()["error"]["code"] == "AUTH_OTP_INVALID"

        with disposable_otp_db.admin_engine.connect() as conn:
            attempts, revoked_at, consumed_at, status = conn.execute(
                text(
                    "SELECT o.attempt_count, o.revoked_at, o.consumed_at, u.account_status "
                    "  FROM mmm.email_otp_challenges o "
                    "  JOIN mmm.users u ON u.id = o.user_id "
                    " WHERE u.normalized_email = :e"
                ),
                {"e": email.lower()},
            ).one()
            assert attempts == 5
            assert revoked_at is not None
            assert consumed_at is None
            assert status == "PENDING_EMAIL"

        # Even the correct OTP must now be rejected.
        r_after = client.post(
            "/api/v1/auth/email/verify-otp",
            json={"email": email, "otp_code": real_otp},
            headers=ORIGIN_HDR,
        )
        assert r_after.status_code == 400
        assert r_after.json()["error"]["code"] == "AUTH_OTP_INVALID"


def test_05_f1_2_1_expired_and_superseded_otp_rejected_and_new_otp_succeeds_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()

    # Subcase A: Expired OTP (past 10m TTL) rejected, account stays PENDING_EMAIL.
    email_exp = f"otp-exp-{secrets.token_hex(4)}@example.test"
    with _build_otp_client(disposable_otp_db, sink) as client:
        assert (
            client.post(
                "/api/v1/auth/register",
                json={
                    "display_name": "OTP Expiry Tester",
                    "email": email_exp,
                    "password": _synthetic_passphrase(),
                },
                headers=ORIGIN_HDR,
            ).status_code
            == 202
        )
        exp_otp = sink.messages[-1].raw_otp
        assert exp_otp is not None

        with disposable_otp_db.admin_engine.begin() as conn:
            updated = conn.execute(
                text(
                    "UPDATE mmm.email_otp_challenges o "
                    "   SET created_at = clock_timestamp() - interval '15 minutes', "
                    "       expires_at = clock_timestamp() - interval '5 minutes' "
                    "  FROM mmm.users u "
                    " WHERE u.id = o.user_id AND u.normalized_email = :e"
                ),
                {"e": email_exp.lower()},
            ).rowcount
            assert updated == 1

        r_exp = client.post(
            "/api/v1/auth/email/verify-otp",
            json={"email": email_exp, "otp_code": exp_otp},
            headers=ORIGIN_HDR,
        )
        assert r_exp.status_code == 400
        assert r_exp.json()["error"]["code"] == "AUTH_OTP_INVALID"

        with disposable_otp_db.admin_engine.connect() as conn:
            status = conn.execute(
                text("SELECT account_status FROM mmm.users WHERE normalized_email = :e"),
                {"e": email_exp.lower()},
            ).scalar_one()
            assert status == "PENDING_EMAIL"

    # Subcase B: Superseded OTP after 60s cooldown rejected; replacement OTP succeeds.
    email_sup = f"otp-sup-{secrets.token_hex(4)}@example.test"
    with _build_otp_client(disposable_otp_db, sink) as client:
        before = len(sink.messages)
        assert (
            client.post(
                "/api/v1/auth/register",
                json={
                    "display_name": "OTP Supersede Tester",
                    "email": email_sup,
                    "password": _synthetic_passphrase(),
                },
                headers=ORIGIN_HDR,
            ).status_code
            == 202
        )
        assert len(sink.messages) == before + 1
        old_msg = sink.messages[-1]
        old_otp = old_msg.raw_otp
        old_token = old_msg.raw_token
        assert old_otp is not None

        with disposable_otp_db.admin_engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE mmm.email_verification_challenges c "
                    "   SET created_at = clock_timestamp() - interval '2 minutes', "
                    "       expires_at = clock_timestamp() + interval '23 hours 58 minutes' "
                    "  FROM mmm.users u "
                    " WHERE u.id = c.user_id AND u.normalized_email = :e "
                    "   AND c.consumed_at IS NULL AND c.revoked_at IS NULL"
                ),
                {"e": email_sup.lower()},
            )
            conn.execute(
                text(
                    "UPDATE mmm.email_otp_challenges o "
                    "   SET created_at = clock_timestamp() - interval '2 minutes', "
                    "       expires_at = clock_timestamp() + interval '8 minutes' "
                    "  FROM mmm.users u "
                    " WHERE u.id = o.user_id AND u.normalized_email = :e "
                    "   AND o.consumed_at IS NULL AND o.revoked_at IS NULL"
                ),
                {"e": email_sup.lower()},
            )

        assert (
            client.post(
                "/api/v1/auth/email/resend",
                json={"email": email_sup},
                headers=ORIGIN_HDR,
            ).status_code
            == 202
        )
        assert len(sink.messages) == before + 2
        new_otp = sink.messages[-1].raw_otp
        assert new_otp is not None

        # Old OTP and old link must both be invalid after supersession.
        if old_otp != new_otp:
            r_old_otp = client.post(
                "/api/v1/auth/email/verify-otp",
                json={"email": email_sup, "otp_code": old_otp},
                headers=ORIGIN_HDR,
            )
            assert r_old_otp.status_code == 400
            assert r_old_otp.json()["error"]["code"] == "AUTH_OTP_INVALID"

        r_old_link = client.post(
            "/api/v1/auth/email/verify",
            json={"token": old_token},
            headers=ORIGIN_HDR,
        )
        assert r_old_link.status_code == 400
        assert r_old_link.json()["error"]["code"] == "AUTH_TOKEN_INVALID"

        # New OTP succeeds.
        r_new_otp = client.post(
            "/api/v1/auth/email/verify-otp",
            json={"email": email_sup, "otp_code": new_otp},
            headers=ORIGIN_HDR,
        )
        assert r_new_otp.status_code == 200
        assert r_new_otp.json()["data"] == {"account_status": "ACTIVE", "email_verified": True}


def test_06_f1_2_1_concurrent_double_otp_verification_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"otp-race-{secrets.token_hex(4)}@example.test"

    with _build_otp_client(disposable_otp_db, sink) as setup_client:
        assert (
            setup_client.post(
                "/api/v1/auth/register",
                json={
                    "display_name": "Double OTP Race",
                    "email": email,
                    "password": _synthetic_passphrase(),
                },
                headers=ORIGIN_HDR,
            ).status_code
            == 202
        )
    otp = sink.messages[0].raw_otp
    assert otp is not None

    barrier = threading.Barrier(2)

    def worker() -> int:
        with _build_otp_client(disposable_otp_db, sink) as c:
            barrier.wait(timeout=10)
            res = c.post(
                "/api/v1/auth/email/verify-otp",
                json={"email": email, "otp_code": otp},
                headers=ORIGIN_HDR,
            )
            return res.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted([f.result() for f in [pool.submit(worker), pool.submit(worker)]])

    assert statuses == [200, 400]

    with disposable_otp_db.admin_engine.connect() as conn:
        status, consumed_count = conn.execute(
            text(
                "SELECT u.account_status, "
                "  (SELECT COUNT(*) FROM mmm.email_otp_challenges o "
                "    WHERE o.user_id = u.id AND o.consumed_at IS NOT NULL) "
                "  FROM mmm.users u WHERE u.normalized_email = :e"
            ),
            {"e": email.lower()},
        ).one()
        assert status == "ACTIVE"
        assert consumed_count == 1


def test_07_f1_2_1_concurrent_link_vs_otp_verification_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"otp-lnk-race-{secrets.token_hex(4)}@example.test"

    with _build_otp_client(disposable_otp_db, sink) as setup_client:
        assert (
            setup_client.post(
                "/api/v1/auth/register",
                json={
                    "display_name": "Link vs OTP Race",
                    "email": email,
                    "password": _synthetic_passphrase(),
                },
                headers=ORIGIN_HDR,
            ).status_code
            == 202
        )
    token = sink.messages[0].raw_token
    otp = sink.messages[0].raw_otp
    assert otp is not None

    barrier = threading.Barrier(2)

    def verify_via_link() -> tuple[str, int]:
        with _build_otp_client(disposable_otp_db, sink) as c:
            barrier.wait(timeout=10)
            res = c.post(
                "/api/v1/auth/email/verify",
                json={"token": token},
                headers=ORIGIN_HDR,
            )
            return ("link", res.status_code)

    def verify_via_otp() -> tuple[str, int]:
        with _build_otp_client(disposable_otp_db, sink) as c:
            barrier.wait(timeout=10)
            res = c.post(
                "/api/v1/auth/email/verify-otp",
                json={"email": email, "otp_code": otp},
                headers=ORIGIN_HDR,
            )
            return ("otp", res.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = [f.result() for f in [pool.submit(verify_via_link), pool.submit(verify_via_otp)]]

    assert sorted(code for _, code in outcomes) == [200, 400]

    with disposable_otp_db.admin_engine.connect() as conn:
        status = conn.execute(
            text("SELECT account_status FROM mmm.users WHERE normalized_email = :e"),
            {"e": email.lower()},
        ).scalar_one()
        link_c, link_r = conn.execute(
            text(
                "SELECT c.consumed_at, c.revoked_at "
                "  FROM mmm.email_verification_challenges c "
                "  JOIN mmm.users u ON u.id = c.user_id "
                " WHERE u.normalized_email = :e"
            ),
            {"e": email.lower()},
        ).one()
        otp_c, otp_r = conn.execute(
            text(
                "SELECT o.consumed_at, o.revoked_at "
                "  FROM mmm.email_otp_challenges o "
                "  JOIN mmm.users u ON u.id = o.user_id "
                " WHERE u.normalized_email = :e"
            ),
            {"e": email.lower()},
        ).one()
        assert status == "ACTIVE"
        winner = next(kind for kind, code in outcomes if code == 200)
        if winner == "link":
            assert link_c is not None and link_r is None
            assert otp_c is None and otp_r is not None
        else:
            assert otp_c is not None and otp_r is None
            assert link_c is None and link_r is not None
