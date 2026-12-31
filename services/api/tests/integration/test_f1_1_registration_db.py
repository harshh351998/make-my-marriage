"""Live disposable PostgreSQL 18.7 integration tests for F1.1 auth API endpoints.

Reuses the dedicated `disposable_otp_db` fixture (`0002a_email_otp`) from
`conftest.py` (never touches `make_my_marriage_dev`). Exercises FastAPI ->
`mmm_auth_app` -> 0001/0002a dual-verification RPCs end to end.
"""

import secrets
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


def _build_live_f1_1_client(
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
        challenge_rate_limit_max=10,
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


def test_f1_1_register_duplicate_cooldown_verify_and_replay_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"f11-{secrets.token_hex(4)}@example.test"
    password = "SyntheticLiveTestPassword!2026"

    with _build_live_f1_1_client(disposable_otp_db, sink) as client:
        # 1. Register new account -> 202 + 1 email captured in memory
        r_reg = client.post(
            "/api/v1/auth/register",
            json={"display_name": "F1.1 Tester", "email": email, "password": password},
            headers=ORIGIN_HDR,
        )
        assert r_reg.status_code == 202
        assert len(sink.messages) == 1
        token = sink.messages[0].raw_token
        assert token not in r_reg.text

        # 2. Duplicate registration -> identical 202 + 0 extra emails
        r_dup = client.post(
            "/api/v1/auth/register",
            json={"display_name": "Dup", "email": email.upper(), "password": password},
            headers=ORIGIN_HDR,
        )
        assert r_dup.status_code == 202
        assert r_dup.json()["data"] == r_reg.json()["data"]
        assert len(sink.messages) == 1

        # 3. Immediate resend hits DB 1-minute cooldown -> silent 202 + 0 extra emails
        r_cool = client.post(
            "/api/v1/auth/email/resend",
            json={"email": email},
            headers=ORIGIN_HDR,
        )
        assert r_cool.status_code == 202
        assert len(sink.messages) == 1

        # 4. Verify raw token -> 200 ACTIVE
        r_ver = client.post(
            "/api/v1/auth/email/verify",
            json={"token": token},
            headers=ORIGIN_HDR,
        )
        assert r_ver.status_code == 200
        assert r_ver.json()["data"] == {"account_status": "ACTIVE", "email_verified": True}

        # 5. Replay same token -> 400 AUTH_TOKEN_INVALID
        r_rep = client.post(
            "/api/v1/auth/email/verify",
            json={"token": token},
            headers=ORIGIN_HDR,
        )
        assert r_rep.status_code == 400
        assert r_rep.json()["error"]["code"] == "AUTH_TOKEN_INVALID"

        # 6. Verify DB stored only digest (never raw token or plaintext password)
        with disposable_otp_db.admin_engine.connect() as conn:
            stored_pw = conn.execute(
                text("SELECT password_hash FROM mmm.users WHERE normalized_email = :e"),
                {"e": email.lower()},
            ).scalar_one()
            assert stored_pw.startswith("$argon2id$")
            assert password not in stored_pw
            raw_token_hits = conn.execute(
                text(
                    "SELECT COUNT(*) FROM mmm.email_verification_challenges WHERE token_hash = :b"
                ),
                {"b": token.encode("utf-8")},
            ).scalar_one()
            assert raw_token_hits == 0


def test_f1_1_expired_verification_token_leaves_account_unverified_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"f11-exp-{secrets.token_hex(4)}@example.test"

    with _build_live_f1_1_client(disposable_otp_db, sink) as client:
        r_reg = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "Expiry Tester",
                "email": email,
                "password": "SyntheticExpiryPassword!2026",
            },
            headers=ORIGIN_HDR,
        )
        assert r_reg.status_code == 202
        assert len(sink.messages) == 1
        token = sink.messages[0].raw_token
        digest = decode_and_hash_opaque_token(token)

        # Backdate both created_at and expires_at to satisfy expires_at > created_at CHECK.
        with disposable_otp_db.admin_engine.begin() as conn:
            updated = conn.execute(
                text(
                    "UPDATE mmm.email_verification_challenges "
                    "   SET created_at = clock_timestamp() - interval '25 hours', "
                    "       expires_at = clock_timestamp() - interval '1 hour' "
                    " WHERE token_hash = :digest"
                ),
                {"digest": digest},
            ).rowcount
            assert updated == 1

        r_ver = client.post(
            "/api/v1/auth/email/verify",
            json={"token": token},
            headers=ORIGIN_HDR,
        )
        assert r_ver.status_code == 400
        assert r_ver.json()["error"]["code"] == "AUTH_TOKEN_INVALID"

        with disposable_otp_db.admin_engine.connect() as conn:
            status, verified_at = conn.execute(
                text(
                    "SELECT account_status, email_verified_at "
                    "  FROM mmm.users "
                    " WHERE normalized_email = :e"
                ),
                {"e": email.lower()},
            ).one()
            assert status == "PENDING_EMAIL"
            assert verified_at is None


def test_f1_1_superseded_challenge_invalidated_and_new_challenge_works_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"f11-sup-{secrets.token_hex(4)}@example.test"

    with _build_live_f1_1_client(disposable_otp_db, sink) as client:
        r_reg = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "Supersede Tester",
                "email": email,
                "password": "SyntheticSupersedePass!2026",
            },
            headers=ORIGIN_HDR,
        )
        assert r_reg.status_code == 202
        assert len(sink.messages) == 1
        old_token = sink.messages[0].raw_token
        old_digest = decode_and_hash_opaque_token(old_token)

        # Move BOTH initial link and OTP challenges past the DB 1-minute cooldown
        # (preserving expires_at > created_at on both tables).
        with disposable_otp_db.admin_engine.begin() as conn:
            updated = conn.execute(
                text(
                    "UPDATE mmm.email_verification_challenges "
                    "   SET created_at = clock_timestamp() - interval '2 minutes', "
                    "       expires_at = clock_timestamp() + interval '23 hours 58 minutes' "
                    " WHERE token_hash = :digest"
                ),
                {"digest": old_digest},
            ).rowcount
            assert updated == 1
            otp_updated = conn.execute(
                text(
                    "UPDATE mmm.email_otp_challenges o "
                    "   SET created_at = clock_timestamp() - interval '2 minutes', "
                    "       expires_at = clock_timestamp() + interval '8 minutes' "
                    "  FROM mmm.users u "
                    " WHERE u.id = o.user_id "
                    "   AND u.normalized_email = :e "
                    "   AND o.consumed_at IS NULL "
                    "   AND o.revoked_at IS NULL"
                ),
                {"e": email.lower()},
            ).rowcount
            assert otp_updated == 1

        r_resend = client.post(
            "/api/v1/auth/email/resend",
            json={"email": email},
            headers=ORIGIN_HDR,
        )
        assert r_resend.status_code == 202
        assert len(sink.messages) == 2
        new_token = sink.messages[1].raw_token
        assert new_token != old_token

        # Old superseded token MUST fail with AUTH_TOKEN_INVALID.
        r_old = client.post(
            "/api/v1/auth/email/verify",
            json={"token": old_token},
            headers=ORIGIN_HDR,
        )
        assert r_old.status_code == 400
        assert r_old.json()["error"]["code"] == "AUTH_TOKEN_INVALID"

        # New token MUST succeed and activate the account.
        r_new = client.post(
            "/api/v1/auth/email/verify",
            json={"token": new_token},
            headers=ORIGIN_HDR,
        )
        assert r_new.status_code == 200
        assert r_new.json()["data"] == {"account_status": "ACTIVE", "email_verified": True}


def test_f1_1_registration_rolls_back_atomically_on_commit_failure_live_db(
    disposable_otp_db: DisposableDB,
) -> None:
    _assert_disposable_target(disposable_otp_db)
    sink = InMemoryEmailSink()
    email = f"f11-rb-{secrets.token_hex(4)}@example.test"

    class _FailOnCommitSession(Session):
        def commit(self) -> None:
            raise SQLAlchemyError("simulated post-RPC failure before commit")

    with _build_live_f1_1_client(
        disposable_otp_db,
        sink,
        session_cls=_FailOnCommitSession,
    ) as client:
        res = client.post(
            "/api/v1/auth/register",
            json={
                "display_name": "Rollback Tester",
                "email": email,
                "password": "SyntheticRollbackPass!2026",
            },
            headers=ORIGIN_HDR,
        )
        assert res.status_code == 500
        assert res.json()["error"]["code"] == "INTERNAL_ERROR"
        assert "simulated post-RPC" not in res.text
        assert len(sink.messages) == 0

    with disposable_otp_db.admin_engine.connect() as conn:
        user_count = conn.execute(
            text("SELECT COUNT(*) FROM mmm.users WHERE normalized_email = :e"),
            {"e": email.lower()},
        ).scalar_one()
        challenge_count = conn.execute(
            text(
                "SELECT COUNT(*) FROM mmm.email_verification_challenges c "
                "JOIN mmm.users u ON u.id = c.user_id "
                "WHERE u.normalized_email = :e"
            ),
            {"e": email.lower()},
        ).scalar_one()
        otp_count = conn.execute(
            text(
                "SELECT COUNT(*) FROM mmm.email_otp_challenges o "
                "JOIN mmm.users u ON u.id = o.user_id "
                "WHERE u.normalized_email = :e"
            ),
            {"e": email.lower()},
        ).scalar_one()
        assert user_count == 0
        assert challenge_count == 0
        assert otp_count == 0
