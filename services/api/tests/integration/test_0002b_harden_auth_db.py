"""Live disposable PostgreSQL 18.7 tests for migration 0002b_harden_auth_locks_acls.

Verifies:
1. Pre-0002b H-3 AB/BA deadlock reproduction (`40P01`) on `disposable_otp_db` (`0002a`).
2. Pre-0002b M-2 legacy RPC baseline ACLs using `pg_proc.proacl` + `aclexplode()` OID 0.
3. Full `0002a -> 0002b -> 0002a -> 0002b` migration round-trip on disposable DB only.
4. Post-0002b barrier-based concurrency across ALL 5 required scenarios (zero `40P01`):
   - Two sessions revoking each other.
   - Two concurrent revoke-all operations.
   - Targeted revoke versus revoke-all.
   - Revocation versus password reset.
   - Revocation versus session rotation.
5. Post-0002b M-2 ACL, ownership, SECURITY DEFINER, search_path, PUBLIC (OID 0),
   direct InsufficientPrivilege rejection, and internal SECURITY DEFINER wrapper call.

Skipped automatically when MMM_TEST_* environment variables are unset.
Never connects to `make_my_marriage_dev`.
"""

import hashlib
import os
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration.conftest import (
    DisposableDB,
    _grant_and_run_migration,
    validate_test_admin_config,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("MMM_TEST_ADMIN_PASSWORD"),
    reason="Set MMM_TEST_ADMIN_* and MMM_TEST_*_PASSWORD vars to run live DB tests",
)

_LEGACY_RPCS = (
    "mmm.register_pending_user_with_verification(varchar, varchar, varchar, text, bytea)",
    "mmm.issue_email_verification_challenge(varchar, bytea)",
    "mmm.complete_email_verification(bytea)",
)

_HARDENED_REVOCATION_RPCS = (
    "mmm.revoke_user_session(bytea, uuid)",
    "mmm.revoke_all_user_sessions(bytea)",
)

_DUAL_CHANNEL_0002A_RPCS = (
    "mmm.register_pending_user_with_link_and_otp("
    "uuid, uuid, varchar, varchar, varchar, text, bytea, bytea)",
    "mmm.lock_pending_user_for_resend(varchar)",
    "mmm.issue_email_verification_bundle(uuid, bytea, uuid, bytea)",
    "mmm.complete_email_verification_and_revoke_otps(bytea)",
    "mmm.get_live_email_otp_for_verify(varchar)",
    "mmm.verify_email_otp_attempt(uuid, uuid, bytea)",
)

_SYNTHETIC_HASH = "$argon2id$v=19$m=19456,t=2,p=1$c3ludGhldGljc2FsdDEy$syntheticdigestvalueonly"


def _assert_disposable_target(db: DisposableDB) -> None:
    assert db.db_name.startswith("make_my_marriage_test_")
    assert db.db_name != "make_my_marriage_dev"


def _sqlstate(exc: BaseException) -> str | None:
    orig = getattr(exc, "orig", None)
    return getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)


def _new_digest() -> bytes:
    return hashlib.sha256(secrets.token_bytes(32)).digest()


def _create_active_user_with_sessions(
    db: DisposableDB,
    *,
    tag: str,
    session_count: int = 2,
) -> tuple[str, list[tuple[str, bytes]]]:
    """Create an ACTIVE verified user + `session_count` live sessions on disposable DB."""
    email = f"r3-{tag}-{uuid4().hex[:10]}@example.invalid"
    uid = uuid4()
    link_digest = _new_digest()
    otp_id = uuid4()
    otp_digest = _new_digest()

    with db.auth_engine.begin() as conn:
        inserted = conn.execute(
            text(
                "SELECT mmm.register_pending_user_with_link_and_otp("
                ":uid, :otp_id, :display_name, :email, :norm_email, "
                ":pw_hash, :link_digest, :otp_digest)"
            ),
            {
                "uid": uid,
                "otp_id": otp_id,
                "display_name": "Round 3 User",
                "email": email,
                "norm_email": email.lower(),
                "pw_hash": _SYNTHETIC_HASH,
                "link_digest": link_digest,
                "otp_digest": otp_digest,
            },
        ).scalar_one()
        assert inserted is True

        conn.execute(
            text("SELECT * FROM mmm.complete_email_verification_and_revoke_otps(:d)"),
            {"d": link_digest},
        )

        sessions: list[tuple[str, bytes]] = []
        for _ in range(session_count):
            digest = _new_digest()
            row = conn.execute(
                text("SELECT id FROM mmm.create_user_session(:uid, :d, 1)"),
                {"uid": uid, "d": digest},
            ).one()
            sessions.append((str(row[0]), digest))

    return str(uid), sessions


def _inspect_function_acl(
    db: DisposableDB,
    signature: str,
) -> dict[str, object]:
    """Resolve function via `to_regprocedure` and inspect owner, SECURITY DEFINER, and ACLs.

    Distinguishes explicitly:
    - Function not found (`to_regprocedure` returns NULL).
    - `PUBLIC` EXECUTE via `pg_proc.proacl` + `aclexplode()` grantee OID 0
      (note: in PostgreSQL, `proacl IS NULL` means default ACL, which GRANTS PUBLIC EXECUTE).
    - `mmm_app` EXECUTE and `mmm_auth_app` EXECUTE via `has_function_privilege`.
    """
    with db.admin_engine.connect() as conn:
        # Cast to bigint so psycopg3 returns a plain Python int instead of regprocedure text.
        oid_val = conn.execute(
            text("SELECT to_regprocedure(:sig)::oid::bigint"),
            {"sig": signature},
        ).scalar_one()
        if oid_val is None:
            raise AssertionError(f"FUNCTION NOT FOUND: {signature}")

        row = conn.execute(
            text(
                """
                SELECT
                    p.oid::bigint,
                    pg_get_userbyid(p.proowner) AS owner_name,
                    p.prosecdef,
                    p.proconfig,
                    (
                        p.proacl IS NULL
                        OR EXISTS (
                            SELECT 1
                            FROM aclexplode(p.proacl) AS acl
                            WHERE acl.grantee = 0 AND acl.privilege_type = 'EXECUTE'
                        )
                    ) AS public_has_exec,
                    p.proacl IS NULL AS uses_default_acl,
                    has_function_privilege('mmm_auth_app', p.oid, 'EXECUTE') AS auth_app_exec,
                    has_function_privilege('mmm_app', p.oid, 'EXECUTE') AS app_exec
                FROM pg_proc AS p
                WHERE p.oid = CAST(:oid AS oid)
                """
            ),
            {"oid": int(oid_val)},
        ).one()
        return {
            "signature": signature,
            "oid": int(row[0]),
            "owner": row[1],
            "prosecdef": bool(row[2]),
            "proconfig": list(row[3] or []),
            "public_has_exec": bool(row[4]),
            "uses_default_acl": bool(row[5]),
            "auth_app_exec": bool(row[6]),
            "app_exec": bool(row[7]),
        }


def _assert_function_acl(
    meta: dict[str, object],
    *,
    expect_auth_app_exec: bool,
    check_search_path: bool = True,
) -> None:
    sig = meta["signature"]
    assert meta["owner"] == "mmm_auth_executor", f"{sig}: unexpected owner {meta['owner']!r}"
    assert meta["prosecdef"] is True, f"{sig}: expected SECURITY DEFINER"
    if check_search_path:
        assert any("search_path=pg_catalog, mmm, pg_temp" in c for c in meta["proconfig"]), (
            f"{sig}: missing safe search_path in proconfig={meta['proconfig']!r}"
        )
    assert meta["uses_default_acl"] is False, f"{sig}: proacl IS NULL (default PUBLIC EXECUTE)"
    assert meta["public_has_exec"] is False, f"{sig}: PUBLIC unexpectedly holds EXECUTE (OID 0)"
    assert meta["app_exec"] is False, f"{sig}: mmm_app unexpectedly holds EXECUTE"
    actual_auth = meta["auth_app_exec"]
    state = "GRANTED" if actual_auth else "DENIED"
    expected = "GRANTED" if expect_auth_app_exec else "DENIED"
    assert actual_auth is expect_auth_app_exec, (
        f"{sig}: mmm_auth_app EXECUTE is {state}, expected {expected}"
    )


# ---------------------------------------------------------------------------
# Phase 1: Pre-0002b checks on disposable_otp_db (0002a_email_otp)
# ---------------------------------------------------------------------------


def test_01_pre_0002b_reproduces_h3_deadlock(disposable_otp_db: DisposableDB) -> None:
    """Deterministically reproduce AB/BA 40P01 deadlock on 0002a revoke_user_session."""
    _assert_disposable_target(disposable_otp_db)
    with disposable_otp_db.admin_engine.connect() as conn:
        rev = conn.execute(text("SELECT version_num FROM mmm.alembic_version")).scalar_one()
        assert rev == "0002a_email_otp"

    _, sessions = _create_active_user_with_sessions(disposable_otp_db, tag="repro", session_count=2)
    (s1_id, s1_digest), (s2_id, s2_digest) = sessions

    barrier = threading.Barrier(2, timeout=5.0)
    outcomes: list[tuple[str, str | None]] = []
    outcomes_lock = threading.Lock()

    def worker(label: str, caller_digest: bytes, target_id: str) -> None:
        stage = "connect"
        try:
            with disposable_otp_db.auth_engine.begin() as conn:
                # NOTE: Do NOT set `deadlock_timeout` here — it is superuser-only (raises 42501).
                # Default PG deadlock_timeout (1s) detects the AB/BA cycle well inside 5s.
                stage = "set_lock_timeout"
                conn.execute(text("SET LOCAL lock_timeout = '5s'"))
                stage = "list_user_sessions"
                # Hold users FOR SHARE + caller_sid FOR SHARE via list_user_sessions.
                conn.execute(
                    text("SELECT * FROM mmm.list_user_sessions(:d)"),
                    {"d": caller_digest},
                ).all()
                stage = "barrier_wait"
                barrier.wait(timeout=5.0)
                stage = "revoke_user_session"
                conn.execute(
                    text("SELECT mmm.revoke_user_session(:d, CAST(:tid AS uuid))"),
                    {"d": caller_digest, "tid": target_id},
                )
            with outcomes_lock:
                outcomes.append((label, "OK"))
        except DBAPIError as exc:
            msg = str(getattr(exc, "orig", exc)).splitlines()[0]
            with outcomes_lock:
                outcomes.append((label, f"{_sqlstate(exc)}@{stage}:{msg}"))
        except threading.BrokenBarrierError:
            with outcomes_lock:
                outcomes.append((label, f"BROKEN_BARRIER@{stage}"))

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(worker, "tx1_s1_revokes_s2", s1_digest, s2_id)
        f2 = pool.submit(worker, "tx2_s2_revokes_s1", s2_digest, s1_id)
        f1.result(timeout=10.0)
        f2.result(timeout=10.0)

    has_deadlock = any(state is not None and state.startswith("40P01@") for _, state in outcomes)
    assert has_deadlock, f"Expected pre-0002b H-3 deadlock (40P01), got: {outcomes}"


def test_02_pre_0002b_confirms_m2_legacy_grants(disposable_otp_db: DisposableDB) -> None:
    """Confirm legacy 0001 RPCs are still executable by mmm_auth_app at 0002a."""
    _assert_disposable_target(disposable_otp_db)
    for sig in _LEGACY_RPCS:
        meta = _inspect_function_acl(disposable_otp_db, sig)
        _assert_function_acl(meta, expect_auth_app_exec=True, check_search_path=False)


def test_03_migration_round_trip_0002a_0002b_0002a_0002b(
    disposable_otp_db: DisposableDB,
) -> None:
    """Verify full 0002a -> 0002b -> 0002a -> 0002b round-trip on disposable DB only."""
    _assert_disposable_target(disposable_otp_db)
    admin_cfg = validate_test_admin_config(
        host=os.environ.get("MMM_TEST_ADMIN_HOST"),
        port_raw=os.environ.get("MMM_TEST_ADMIN_PORT"),
        user=os.environ.get("MMM_TEST_ADMIN_USER"),
        password=os.environ.get("MMM_TEST_ADMIN_PASSWORD"),
    )
    migrator_pw = os.environ["MMM_TEST_MIGRATOR_PASSWORD"]

    steps = [
        ("upgrade", "0002b_harden_auth_locks_acls", False),
        ("downgrade", "0002a_email_otp", True),
        ("upgrade", "0002b_harden_auth_locks_acls", False),
    ]
    for action, target_rev, expected_legacy_exec in steps:
        with disposable_otp_db.admin_engine.connect() as conn:
            _grant_and_run_migration(
                conn,
                admin_cfg=admin_cfg,
                db_name=disposable_otp_db.db_name,
                run_id=disposable_otp_db.run_id,
                migrator_pw=migrator_pw,
                target_revision=target_rev,
                action=action,
            )
            current_rev = conn.execute(
                text("SELECT version_num FROM mmm.alembic_version")
            ).scalar_one()
            assert current_rev == target_rev

        for sig in _LEGACY_RPCS:
            meta = _inspect_function_acl(disposable_otp_db, sig)
            _assert_function_acl(
                meta,
                expect_auth_app_exec=expected_legacy_exec,
                check_search_path=False,
            )


# ---------------------------------------------------------------------------
# Phase 2: Post-0002b checks on disposable_0002b_db (0002b_harden_auth_locks_acls)
# ---------------------------------------------------------------------------


def _run_barrier_pair(
    fn1,
    fn2,
    *,
    timeout: float = 10.0,
) -> tuple[tuple[str, object], tuple[str, object]]:
    barrier = threading.Barrier(2, timeout=5.0)
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(fn1, barrier)
        f2 = pool.submit(fn2, barrier)
        return f1.result(timeout=timeout), f2.result(timeout=timeout)


def _exec_revocation_call(
    db: DisposableDB, barrier: threading.Barrier, sql: str, params: dict
) -> tuple[str, object]:
    stage = "connect"
    try:
        with db.auth_engine.begin() as conn:
            # NOTE: Do NOT set `deadlock_timeout` here — it is superuser-only (raises 42501).
            stage = "set_lock_timeout"
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            stage = "barrier_wait"
            barrier.wait(timeout=5.0)
            stage = sql
            res = conn.execute(text(sql), params).scalar_one()
            return ("OK", res)
    except DBAPIError as exc:
        code = _sqlstate(exc)
        msg = str(getattr(exc, "orig", exc)).splitlines()[0]
        assert code != "40P01", f"Unexpected H-3 deadlock (40P01) at {stage}: {msg}"
        assert code != "55P03", f"Unexpected lock timeout (55P03) at {stage}: {msg}"
        assert code != "42501", f"Unexpected permission error (42501) at {stage}: {msg}"
        return ("ERR", f"{code}@{stage}:{msg}")


def test_04_post_0002b_concurrent_mutual_targeted_revoke_no_deadlock(
    disposable_0002b_db: DisposableDB,
) -> None:
    """Scenario 1: s1 revokes s2 while s2 revokes s1 (5 rounds, zero 40P01)."""
    _assert_disposable_target(disposable_0002b_db)
    for i in range(5):
        uid, sessions = _create_active_user_with_sessions(
            disposable_0002b_db, tag=f"mutual-{i}", session_count=2
        )
        (s1_id, s1_d), (s2_id, s2_d) = sessions
        r1, r2 = _run_barrier_pair(
            lambda b: _exec_revocation_call(
                disposable_0002b_db,
                b,
                "SELECT mmm.revoke_user_session(:d, CAST(:tid AS uuid))",
                {"d": s1_d, "tid": s2_id},
            ),
            lambda b: _exec_revocation_call(
                disposable_0002b_db,
                b,
                "SELECT mmm.revoke_user_session(:d, CAST(:tid AS uuid))",
                {"d": s2_d, "tid": s1_id},
            ),
        )
        statuses = {r1[0], r2[0]}
        assert "OK" in statuses
        for status, payload in (r1, r2):
            if status == "ERR":
                assert "AUTH_SESSION_EXPIRED" in str(payload)

        with disposable_0002b_db.admin_engine.connect() as conn:
            live = conn.execute(
                text(
                    "SELECT COUNT(*) FROM mmm.user_sessions "
                    "WHERE user_id = CAST(:uid AS uuid) AND revoked_at IS NULL"
                ),
                {"uid": uid},
            ).scalar_one()
            assert live in (0, 1)


def test_05_post_0002b_concurrent_revoke_all_no_deadlock(
    disposable_0002b_db: DisposableDB,
) -> None:
    """Scenario 2: two concurrent revoke_all_user_sessions on same user (zero 40P01)."""
    _assert_disposable_target(disposable_0002b_db)
    for i in range(5):
        uid, sessions = _create_active_user_with_sessions(
            disposable_0002b_db, tag=f"revall-{i}", session_count=3
        )
        (_, s1_d), (_, s2_d), _ = sessions
        r1, r2 = _run_barrier_pair(
            lambda b: _exec_revocation_call(
                disposable_0002b_db,
                b,
                "SELECT mmm.revoke_all_user_sessions(:d)",
                {"d": s1_d},
            ),
            lambda b: _exec_revocation_call(
                disposable_0002b_db,
                b,
                "SELECT mmm.revoke_all_user_sessions(:d)",
                {"d": s2_d},
            ),
        )
        # Exactly one winner revokes all 3 sessions; loser gets AUTH_SESSION_EXPIRED.
        assert sorted([r1[0], r2[0]]) == ["ERR", "OK"]
        winner = r1 if r1[0] == "OK" else r2
        loser = r1 if r1[0] == "ERR" else r2
        assert winner[1] == 3
        assert "AUTH_SESSION_EXPIRED" in str(loser[1])

        with disposable_0002b_db.admin_engine.connect() as conn:
            live = conn.execute(
                text(
                    "SELECT COUNT(*) FROM mmm.user_sessions "
                    "WHERE user_id = CAST(:uid AS uuid) AND revoked_at IS NULL"
                ),
                {"uid": uid},
            ).scalar_one()
            assert live == 0


def test_06_post_0002b_targeted_revoke_vs_revoke_all_no_deadlock(
    disposable_0002b_db: DisposableDB,
) -> None:
    """Scenario 3: targeted revoke(s1, s2) vs revoke_all(s2) (zero 40P01)."""
    _assert_disposable_target(disposable_0002b_db)
    for i in range(5):
        uid, sessions = _create_active_user_with_sessions(
            disposable_0002b_db, tag=f"mix-{i}", session_count=3
        )
        (_, s1_d), (s2_id, s2_d), _ = sessions
        r1, r2 = _run_barrier_pair(
            lambda b: _exec_revocation_call(
                disposable_0002b_db,
                b,
                "SELECT mmm.revoke_user_session(:d, CAST(:tid AS uuid))",
                {"d": s1_d, "tid": s2_id},
            ),
            lambda b: _exec_revocation_call(
                disposable_0002b_db,
                b,
                "SELECT mmm.revoke_all_user_sessions(:d)",
                {"d": s2_d},
            ),
        )
        assert "OK" in {r1[0], r2[0]}
        for status, payload in (r1, r2):
            if status == "ERR":
                assert "AUTH_SESSION_EXPIRED" in str(payload)

        with disposable_0002b_db.admin_engine.connect() as conn:
            live = conn.execute(
                text(
                    "SELECT COUNT(*) FROM mmm.user_sessions "
                    "WHERE user_id = CAST(:uid AS uuid) AND revoked_at IS NULL"
                ),
                {"uid": uid},
            ).scalar_one()
            assert live in (0, 2)


def test_07_post_0002b_revocation_vs_password_reset_no_deadlock(
    disposable_0002b_db: DisposableDB,
) -> None:
    """Scenario 4: revocation vs complete_password_reset (zero 40P01)."""
    _assert_disposable_target(disposable_0002b_db)
    for i in range(5):
        uid, sessions = _create_active_user_with_sessions(
            disposable_0002b_db, tag=f"reset-{i}", session_count=2
        )
        (_, s1_d), _ = sessions
        reset_digest = _new_digest()
        with disposable_0002b_db.admin_engine.connect() as conn:
            email = conn.execute(
                text("SELECT email FROM mmm.users WHERE id = CAST(:uid AS uuid)"),
                {"uid": uid},
            ).scalar_one()
        with disposable_0002b_db.auth_engine.begin() as conn:
            issued = conn.execute(
                text("SELECT mmm.issue_password_reset_challenge(:e, :d)"),
                {"e": email, "d": reset_digest},
            ).scalar_one()
            assert issued is True

        r1, r2 = _run_barrier_pair(
            lambda b: _exec_revocation_call(
                disposable_0002b_db,
                b,
                "SELECT mmm.revoke_all_user_sessions(:d)",
                {"d": s1_d},
            ),
            lambda b: _exec_revocation_call(
                disposable_0002b_db,
                b,
                "SELECT mmm.complete_password_reset(:d, :pw)",
                {"d": reset_digest, "pw": _SYNTHETIC_HASH},
            ),
        )
        # Password reset always succeeds (even if revoke_all ran first); zero 40P01.
        assert r2 == ("OK", True)
        if r1[0] == "ERR":
            assert "AUTH_SESSION_EXPIRED" in str(r1[1])

        with disposable_0002b_db.admin_engine.connect() as conn:
            live = conn.execute(
                text(
                    "SELECT COUNT(*) FROM mmm.user_sessions "
                    "WHERE user_id = CAST(:uid AS uuid) AND revoked_at IS NULL"
                ),
                {"uid": uid},
            ).scalar_one()
            assert live == 0


def test_08_post_0002b_revocation_vs_session_rotation_no_deadlock(
    disposable_0002b_db: DisposableDB,
) -> None:
    """Scenario 5: revoke_user_session(s2, s1) vs rotate_user_session(s1) (zero 40P01)."""
    _assert_disposable_target(disposable_0002b_db)
    for i in range(5):
        uid, sessions = _create_active_user_with_sessions(
            disposable_0002b_db, tag=f"rot-{i}", session_count=2
        )
        (s1_id, s1_d), (_, s2_d) = sessions
        new_digest = _new_digest()

        r1, r2 = _run_barrier_pair(
            lambda b: _exec_revocation_call(
                disposable_0002b_db,
                b,
                "SELECT mmm.revoke_user_session(:d, CAST(:tid AS uuid))",
                {"d": s2_d, "tid": s1_id},
            ),
            lambda b: _exec_revocation_call(
                disposable_0002b_db,
                b,
                "SELECT id FROM mmm.rotate_user_session(:old, :new, 1)",
                {"old": s1_d, "new": new_digest},
            ),
        )
        assert r1 == ("OK", True)
        if r2[0] == "ERR":
            assert "AUTH_SESSION_EXPIRED" in str(r2[1])

        with disposable_0002b_db.admin_engine.connect() as conn:
            s1_revoked = conn.execute(
                text("SELECT revoked_at FROM mmm.user_sessions WHERE id = CAST(:sid AS uuid)"),
                {"sid": s1_id},
            ).scalar_one()
            assert s1_revoked is not None


def test_09_post_0002b_acls_ownership_public_oid0_and_direct_denial(
    disposable_0002b_db: DisposableDB,
) -> None:
    """Verify M-2 & H-3 ACLs via pg_proc.proacl + aclexplode() grantee OID 0."""
    _assert_disposable_target(disposable_0002b_db)

    # Zero permanent pg_auth_members edges involving mmm_* roles.
    with disposable_0002b_db.admin_engine.connect() as conn:
        edges = conn.execute(
            text(
                """
                SELECT COUNT(*)
                FROM pg_auth_members am
                JOIN pg_roles r ON r.oid = am.roleid
                JOIN pg_roles m ON m.oid = am.member
                WHERE r.rolname LIKE 'mmm\\_%' ESCAPE '\\'
                   OR m.rolname LIKE 'mmm\\_%' ESCAPE '\\'
                """
            )
        ).scalar_one()
        assert edges == 0

    for sig in _LEGACY_RPCS:
        meta = _inspect_function_acl(disposable_0002b_db, sig)
        _assert_function_acl(meta, expect_auth_app_exec=False, check_search_path=True)

    for sig in _HARDENED_REVOCATION_RPCS + _DUAL_CHANNEL_0002A_RPCS:
        meta = _inspect_function_acl(disposable_0002b_db, sig)
        _assert_function_acl(meta, expect_auth_app_exec=True, check_search_path=True)

    # Confirm direct invocation by mmm_auth_app fails with InsufficientPrivilege (42501).
    legacy_calls = [
        (
            "SELECT mmm.register_pending_user_with_verification("
            "'n', 'a@b.invalid', 'a@b.invalid', 'h', :d)",
            {"d": _new_digest()},
        ),
        (
            "SELECT mmm.issue_email_verification_challenge('a@b.invalid', :d)",
            {"d": _new_digest()},
        ),
        (
            "SELECT * FROM mmm.complete_email_verification(:d)",
            {"d": _new_digest()},
        ),
    ]
    for sql, params in legacy_calls:
        with disposable_0002b_db.auth_engine.begin() as conn:
            with pytest.raises(DBAPIError) as exc_info:
                conn.execute(text(sql), params)
            assert _sqlstate(exc_info.value) == "42501"


def test_10_post_0002b_internal_wrapper_and_foreign_revoke_semantics(
    disposable_0002b_db: DisposableDB,
) -> None:
    """Internal wrapper still invokes complete_email_verification; ownership checks preserved."""
    _assert_disposable_target(disposable_0002b_db)
    email = f"r3-wrap-{uuid4().hex[:10]}@example.invalid"
    uid = uuid4()
    otp_id = uuid4()
    link_digest = _new_digest()
    otp_digest = _new_digest()

    with disposable_0002b_db.auth_engine.begin() as conn:
        assert (
            conn.execute(
                text(
                    "SELECT mmm.register_pending_user_with_link_and_otp("
                    ":uid, :oid, 'Wrap User', :e, :ne, :h, :ld, :od)"
                ),
                {
                    "uid": uid,
                    "oid": otp_id,
                    "e": email,
                    "ne": email,
                    "h": _SYNTHETIC_HASH,
                    "ld": link_digest,
                    "od": otp_digest,
                },
            ).scalar_one()
            is True
        )

        # Wrapper must succeed even though mmm_auth_app cannot call complete_email_verification.
        res = conn.execute(
            text(
                "SELECT user_id, account_status, email_verified_at "
                "FROM mmm.complete_email_verification_and_revoke_otps(:d)"
            ),
            {"d": link_digest},
        ).one()
        assert str(res[0]) == str(uid)
        assert res[1] == "ACTIVE"
        assert res[2] is not None

    with disposable_0002b_db.admin_engine.connect() as conn:
        revoked_at = conn.execute(
            text("SELECT revoked_at FROM mmm.email_otp_challenges WHERE id = :oid"),
            {"oid": otp_id},
        ).scalar_one()
        assert revoked_at is not None

    # Foreign session targeted revoke must return FALSE (preserving 404 semantics).
    _, s_a = _create_active_user_with_sessions(disposable_0002b_db, tag="own-a", session_count=1)
    _, s_b = _create_active_user_with_sessions(disposable_0002b_db, tag="own-b", session_count=1)
    with disposable_0002b_db.auth_engine.begin() as conn:
        result = conn.execute(
            text("SELECT mmm.revoke_user_session(:d, CAST(:tid AS uuid))"),
            {"d": s_a[0][1], "tid": s_b[0][0]},
        ).scalar_one()
        assert result is False
