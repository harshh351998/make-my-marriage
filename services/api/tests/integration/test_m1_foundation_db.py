"""M1 foundation integration tests against a disposable PostgreSQL 18.7 database.

Covers all 12 test groups from Physical-Database-Design-v1.0.md section 11,
including independent-session READ COMMITTED concurrency tests.
"""

import hashlib
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

from tests.integration.conftest import DisposableDB


def _digest() -> bytes:
    return hashlib.sha256(secrets.token_bytes(32)).digest()


def _create_verified_user_and_session(db: DisposableDB, label: str) -> tuple[UUID, bytes]:
    email = f"{label}-{secrets.token_hex(4)}@example.test"
    verif_digest = _digest()
    session_digest = _digest()
    with db.auth_engine.begin() as conn:
        should_send = conn.execute(
            text(
                "SELECT mmm.register_pending_user_with_verification("
                ":name, :email, :norm, :pw, :digest)"
            ),
            {
                "name": label,
                "email": email,
                "norm": email.lower(),
                "pw": "$argon2id$v=19$synthetic-test-hash",
                "digest": verif_digest,
            },
        ).scalar_one()
        assert should_send is True
        user_id = conn.execute(
            text("SELECT user_id FROM mmm.complete_email_verification(:digest)"),
            {"digest": verif_digest},
        ).scalar_one()
        conn.execute(
            text("SELECT * FROM mmm.create_user_session(:uid, :digest, 1)"),
            {"uid": user_id, "digest": session_digest},
        )
    return user_id, session_digest


def _seed_workspace_membership(
    db: DisposableDB,
    *,
    actor_uid: UUID,
    ws_id: UUID,
    member_uid: UUID,
    op_code: str = "test.seed",
) -> UUID:
    wm_id = uuid4()
    with db.admin_engine.connect().execution_options(isolation_level="READ COMMITTED") as conn:
        with conn.begin():
            ctx_id = conn.execute(
                text(
                    "INSERT INTO mmm.operation_contexts "
                    "(actor_user_id, operation_code, workspace_id, target_type, target_id) "
                    "VALUES (:u, :op, :ws, 'workspace_membership', :m) RETURNING context_id"
                ),
                {"u": actor_uid, "op": op_code, "ws": ws_id, "m": wm_id},
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO mmm.workspace_memberships (id, workspace_id, user_id, status) "
                    "VALUES (:m, :ws, :u, 'ACTIVE')"
                ),
                {"m": wm_id, "ws": ws_id, "u": member_uid},
            )
            conn.execute(
                text("DELETE FROM mmm.operation_contexts WHERE context_id = :c"),
                {"c": ctx_id},
            )
    return wm_id


def _create_workspace_wedding_and_member(
    db: DisposableDB,
) -> tuple[UUID, bytes, UUID, UUID, UUID, UUID, UUID, UUID, UUID]:
    owner_uid, owner_sess = _create_verified_user_and_session(db, "owner")
    member_uid, _member_sess = _create_verified_user_and_session(db, "member")
    with db.app_engine.begin() as conn:
        ws_id, _name, _status, owner_mid = conn.execute(
            text("SELECT * FROM mmm.create_workspace_with_owner(:s, 'Test Workspace')"),
            {"s": owner_sess},
        ).one()
        wedding_id, _ws, _wst, bride_fid, _groom_fid = conn.execute(
            text(
                "SELECT * FROM mmm.create_wedding_with_families("
                ":s, :ws, 'Test Wedding', 'A', 'B', NULL, 'Asia/Kolkata')"
            ),
            {"s": owner_sess, "ws": ws_id},
        ).one()
    wm_id = _seed_workspace_membership(db, actor_uid=owner_uid, ws_id=ws_id, member_uid=member_uid)
    with db.app_engine.begin() as conn:
        fm_id = conn.execute(
            text("SELECT id FROM mmm.add_family_membership(:s, :w, :f, :wm, :u)"),
            {"s": owner_sess, "w": wedding_id, "f": bride_fid, "wm": wm_id, "u": member_uid},
        ).scalar_one()
    return owner_uid, owner_sess, ws_id, owner_mid, wedding_id, bride_fid, member_uid, wm_id, fm_id


_AUTH_APP_RPCS = (
    "mmm.register_pending_user_with_verification(varchar, varchar, varchar, text, bytea)",
    "mmm.lookup_login_credential(varchar)",
    "mmm.issue_email_verification_challenge(varchar, bytea)",
    "mmm.complete_email_verification(bytea)",
    "mmm.create_user_session(uuid, bytea, integer)",
    "mmm.resolve_user_session(bytea)",
    "mmm.list_user_sessions(bytea)",
    "mmm.revoke_user_session(bytea)",
    "mmm.revoke_user_session(bytea, uuid)",
    "mmm.revoke_all_user_sessions(bytea)",
    "mmm.rotate_user_session(bytea, bytea, integer)",
    "mmm.issue_password_reset_challenge(varchar, bytea)",
    "mmm.complete_password_reset(bytea, text)",
)
_APP_RPCS = (
    "mmm.create_workspace_with_owner(bytea, varchar, bytea)",
    (
        "mmm.create_wedding_with_families("
        "bytea, uuid, varchar, varchar, varchar, date, varchar, bytea)"
    ),
    "mmm.suspend_workspace_membership(bytea, uuid, uuid, text, bytea)",
    "mmm.restore_workspace_membership(bytea, uuid, uuid, text, bytea)",
    "mmm.end_workspace_membership(bytea, uuid, uuid, text, bytea)",
    "mmm.add_family_membership(bytea, uuid, uuid, uuid, uuid, bytea)",
)


def test_01_catalog_owners_search_path_privileges_and_temp_grants_revoked(
    disposable_db: DisposableDB,
) -> None:
    with disposable_db.admin_engine.connect() as conn:
        cur_db = conn.execute(text("SELECT current_database()")).scalar_one()
        assert cur_db == disposable_db.db_name and cur_db != "make_my_marriage_dev"

        # Zero permanent role edges among mmm_* roles after migration window closes.
        edges = conn.execute(
            text(
                "SELECT r.rolname, m.rolname FROM pg_auth_members am "
                "JOIN pg_roles r ON r.oid = am.roleid "
                "JOIN pg_roles m ON m.oid = am.member "
                "WHERE r.rolname LIKE 'mmm_%' AND m.rolname LIKE 'mmm_%'"
            )
        ).all()
        assert edges == []

        # Exact 15 distinct physical tables owned by mmm_schema_owner.
        tables = conn.execute(
            text(
                "SELECT c.relname, pg_get_userbyid(c.relowner) FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'mmm' AND c.relkind = 'r' "
                "AND c.relname <> 'alembic_version' "
                "ORDER BY c.relname"
            )
        ).all()
        assert len(tables) == 15
        assert all(owner == "mmm_schema_owner" for _, owner in tables)

        # Every SECURITY DEFINER function in mmm has fixed search_path.
        bad_funcs = conn.execute(
            text(
                "SELECT p.proname FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'mmm' AND p.prosecdef "
                "AND NOT COALESCE("
                "  'search_path=pg_catalog, mmm, pg_temp' = ANY(p.proconfig), FALSE)"
            )
        ).all()
        assert bad_funcs == []

        # PUBLIC has zero privileges on database and mmm schema.
        public_db_privs = conn.execute(
            text(
                "SELECT privilege_type FROM pg_database d, "
                "aclexplode(COALESCE(d.datacl, acldefault('d', d.datdba))) a "
                "WHERE d.datname = current_database() AND a.grantee = 0"
            )
        ).all()
        assert public_db_privs == []

        public_schema_privs = conn.execute(
            text(
                "SELECT privilege_type FROM pg_namespace n, "
                "aclexplode(COALESCE(n.nspacl, acldefault('n', n.nspowner))) a "
                "WHERE n.nspname = 'mmm' AND a.grantee = 0"
            )
        ).all()
        assert public_schema_privs == []

        # Per-function EXECUTE privilege matrix.
        for sig in _AUTH_APP_RPCS:
            assert (
                conn.execute(
                    text("SELECT has_function_privilege('mmm_auth_app', :s, 'EXECUTE')"), {"s": sig}
                ).scalar_one()
                is True
            )
            assert (
                conn.execute(
                    text("SELECT has_function_privilege('mmm_app', :s, 'EXECUTE')"), {"s": sig}
                ).scalar_one()
                is False
            )

        for sig in _APP_RPCS:
            assert (
                conn.execute(
                    text("SELECT has_function_privilege('mmm_app', :s, 'EXECUTE')"), {"s": sig}
                ).scalar_one()
                is True
            )
            assert (
                conn.execute(
                    text("SELECT has_function_privilege('mmm_auth_app', :s, 'EXECUTE')"), {"s": sig}
                ).scalar_one()
                is False
            )

        validator_sig = "mmm.validate_session_for_operation(bytea, boolean)"
        assert (
            conn.execute(
                text("SELECT has_function_privilege('mmm_operation_executor', :s, 'EXECUTE')"),
                {"s": validator_sig},
            ).scalar_one()
            is True
        )
        for role in ("mmm_app", "mmm_auth_app", "mmm_history_writer"):
            assert (
                conn.execute(
                    text("SELECT has_function_privilege(:r, :s, 'EXECUTE')"),
                    {"r": role, "s": validator_sig},
                ).scalar_one()
                is False
            )

        lock_user_sig = "mmm.lock_eligible_user_for_operation(uuid)"
        assert (
            conn.execute(
                text("SELECT has_function_privilege('mmm_operation_executor', :s, 'EXECUTE')"),
                {"s": lock_user_sig},
            ).scalar_one()
            is True
        )
        for role in ("mmm_app", "mmm_auth_app", "mmm_history_writer"):
            assert (
                conn.execute(
                    text("SELECT has_function_privilege(:r, :s, 'EXECUTE')"),
                    {"r": role, "s": lock_user_sig},
                ).scalar_one()
                is False
            )

        read_ctx_sig = "mmm.read_current_operation_context()"
        assert (
            conn.execute(
                text("SELECT has_function_privilege('mmm_history_writer', :s, 'EXECUTE')"),
                {"s": read_ctx_sig},
            ).scalar_one()
            is True
        )
        for role in ("mmm_app", "mmm_auth_app"):
            assert (
                conn.execute(
                    text("SELECT has_function_privilege(:r, :s, 'EXECUTE')"),
                    {"r": role, "s": read_ctx_sig},
                ).scalar_one()
                is False
            )

        # Internal helper has zero runtime EXECUTE.
        internal_sig = "mmm.has_effective_family_access(uuid, uuid, uuid)"
        for role in ("mmm_app", "mmm_auth_app"):
            assert (
                conn.execute(
                    text("SELECT has_function_privilege(:r, :s, 'EXECUTE')"),
                    {"r": role, "s": internal_sig},
                ).scalar_one()
                is False
            )

        # Verify PUBLIC has zero EXECUTE on any function in schema mmm.
        public_fn_exec = conn.execute(
            text(
                "SELECT p.proname FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid = p.pronamespace, "
                "aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) a "
                "WHERE n.nspname = 'mmm' AND a.grantee = 0 AND a.privilege_type = 'EXECUTE'"
            )
        ).all()
        assert public_fn_exec == []


def test_02_direct_sql_denials_for_mmm_app(disposable_db: DisposableDB) -> None:
    forbidden_statements = [
        "SELECT 1 FROM mmm.users LIMIT 1",
        "SELECT 1 FROM mmm.user_sessions LIMIT 1",
        "SELECT 1 FROM mmm.operation_contexts LIMIT 1",
        "SELECT 1 FROM mmm.workspace_ownership_history LIMIT 1",
        "SELECT 1 FROM mmm.workspace_membership_events LIMIT 1",
        "SELECT 1 FROM mmm.family_memberships LIMIT 1",
        "SELECT 1 FROM mmm.family_membership_events LIMIT 1",
        "SELECT 1 FROM mmm.family_lifecycle_history LIMIT 1",
        "UPDATE mmm.family_memberships SET status = 'ENDED' WHERE false",
        "DELETE FROM mmm.family_memberships WHERE false",
        "UPDATE mmm.workspace_memberships SET status = 'ENDED' WHERE false",
        "DELETE FROM mmm.workspace_memberships WHERE false",
        "UPDATE mmm.operation_contexts SET operation_code = 'x' WHERE false",
        "DELETE FROM mmm.operation_contexts WHERE false",
        "UPDATE mmm.workspace_ownership_history SET reason = 'x' WHERE false",
        "DELETE FROM mmm.workspace_ownership_history WHERE false",
        "DELETE FROM mmm.family_membership_events WHERE false",
        "UPDATE mmm.users SET account_status = 'ACTIVE' WHERE false",
        "DELETE FROM mmm.user_sessions WHERE false",
        "SELECT * FROM mmm.lookup_login_credential('a@b.test')",
        "SELECT * FROM mmm.validate_session_for_operation(decode(repeat('00', 32), 'hex'))",
        (
            "SELECT * FROM mmm.end_family_membership("
            "decode(repeat('00', 32), 'hex'), gen_random_uuid())"
        ),
        "SET ROLE mmm_operation_executor",
        "SET ROLE mmm_history_writer",
        "SET ROLE mmm_schema_owner",
    ]
    for sql in forbidden_statements:
        with disposable_db.app_engine.begin() as conn:
            with pytest.raises(ProgrammingError):
                conn.execute(text(sql))


def test_03_direct_sql_denials_for_mmm_auth_app(disposable_db: DisposableDB) -> None:
    forbidden_statements = [
        "SELECT 1 FROM mmm.users LIMIT 1",
        "UPDATE mmm.users SET account_status = 'ACTIVE' WHERE false",
        "DELETE FROM mmm.user_sessions WHERE false",
        "SELECT 1 FROM mmm.workspaces LIMIT 1",
        "UPDATE mmm.workspaces SET display_name = 'x' WHERE false",
        "SELECT * FROM mmm.create_workspace_with_owner(decode(repeat('00', 32), 'hex'), 'x')",
        "SELECT * FROM mmm.validate_session_for_operation(decode(repeat('00', 32), 'hex'))",
        "SET ROLE mmm_auth_executor",
        "SET ROLE mmm_operation_executor",
        "SET ROLE mmm_history_writer",
        "SET ROLE mmm_schema_owner",
    ]
    for sql in forbidden_statements:
        with disposable_db.auth_engine.begin() as conn:
            with pytest.raises(ProgrammingError):
                conn.execute(text(sql))


def test_04_forged_actor_and_malformed_digest_rejected(disposable_db: DisposableDB) -> None:
    with disposable_db.app_engine.begin() as conn:
        conn.execute(text(f"SET LOCAL app.actor_user_id = '{uuid4()}'"))
        with pytest.raises(DBAPIError):
            conn.execute(
                text("SELECT * FROM mmm.create_workspace_with_owner(:d, 'Spoof')"),
                {"d": b"too-short"},
            )


def test_05_replay_rotation_revocation_and_lock_wait_expiry(disposable_db: DisposableDB) -> None:
    email = f"replay-{secrets.token_hex(4)}@example.test"
    verif = _digest()
    reset = _digest()
    sess = _digest()
    rotated = _digest()
    with disposable_db.auth_engine.begin() as conn:
        conn.execute(
            text("SELECT mmm.register_pending_user_with_verification('R', :e, :e, 'hash1', :d)"),
            {"e": email, "d": verif},
        )
        uid = conn.execute(
            text("SELECT user_id FROM mmm.complete_email_verification(:d)"),
            {"d": verif},
        ).scalar_one()
    # Email verification token replay rejected.
    with disposable_db.auth_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="AUTH_TOKEN_INVALID"):
            conn.execute(text("SELECT * FROM mmm.complete_email_verification(:d)"), {"d": verif})

    # Session rotation invalidates old digest.
    with disposable_db.auth_engine.begin() as conn:
        conn.execute(
            text("SELECT * FROM mmm.create_user_session(:u, :d, 1)"), {"u": uid, "d": sess}
        )
        conn.execute(
            text("SELECT * FROM mmm.rotate_user_session(:old, :new, 1)"),
            {"old": sess, "new": rotated},
        )
    with disposable_db.auth_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="AUTH_SESSION_EXPIRED"):
            conn.execute(text("SELECT * FROM mmm.resolve_user_session(:d)"), {"d": sess})

    # Password reset bumps credential_version and revokes all sessions; replay rejected.
    with disposable_db.auth_engine.begin() as conn:
        assert (
            conn.execute(
                text("SELECT mmm.issue_password_reset_challenge(:e, :d)"),
                {"e": email, "d": reset},
            ).scalar_one()
            is True
        )
        assert (
            conn.execute(
                text("SELECT mmm.complete_password_reset(:d, 'hash2')"),
                {"d": reset},
            ).scalar_one()
            is True
        )
    with disposable_db.auth_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="AUTH_TOKEN_INVALID"):
            conn.execute(
                text("SELECT mmm.complete_password_reset(:d, 'hash3')"),
                {"d": reset},
            )
    with disposable_db.auth_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="AUTH_SESSION_EXPIRED"):
            conn.execute(text("SELECT * FROM mmm.resolve_user_session(:d)"), {"d": rotated})
    with disposable_db.auth_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="AUTH_INVALID_CREDENTIALS"):
            conn.execute(
                text("SELECT * FROM mmm.create_user_session(:u, :d, 1)"),
                {"u": uid, "d": _digest()},
            )

    # Expiry crossing during lock wait must fail closed via clock_timestamp().
    wait_sess = _digest()
    with disposable_db.auth_engine.begin() as conn:
        conn.execute(
            text("SELECT * FROM mmm.create_user_session(:u, :d, 2)"),
            {"u": uid, "d": wait_sess},
        )
    with disposable_db.admin_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE mmm.user_sessions "
                "SET idle_expires_at = clock_timestamp() + interval '400 milliseconds' "
                "WHERE secret_hash = :d"
            ),
            {"d": wait_sess},
        )

    lock_held = threading.Event()

    def hold_lock() -> None:
        with disposable_db.admin_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            with conn.begin():
                conn.execute(
                    text("SELECT id FROM mmm.user_sessions WHERE secret_hash = :d FOR UPDATE"),
                    {"d": wait_sess},
                ).one()
                lock_held.set()
                time.sleep(0.65)

    def resolve_after_wait() -> str:
        assert lock_held.wait(timeout=3.0)
        try:
            with disposable_db.auth_engine.connect().execution_options(
                isolation_level="READ COMMITTED"
            ) as conn:
                with conn.begin():
                    conn.execute(
                        text("SELECT * FROM mmm.resolve_user_session(:d)"),
                        {"d": wait_sess},
                    )
            return "allowed"
        except DBAPIError as exc:
            return "expired" if "AUTH_SESSION_EXPIRED" in str(exc) else str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_hold = pool.submit(hold_lock)
        f_res = pool.submit(resolve_after_wait)
        f_hold.result()
        assert f_res.result() == "expired"


def test_06_owner_protection_dfr15_dfr16_cross_ws_and_immutability(
    disposable_db: DisposableDB,
) -> None:
    (
        owner_uid,
        owner_sess,
        ws_id,
        owner_mid,
        wedding_id,
        bride_fid,
        member_uid,
        wm1,
        fm1,
    ) = _create_workspace_wedding_and_member(disposable_db)

    # Unverified PENDING_EMAIL cannot create session or workspace.
    pending_email = f"pending-{secrets.token_hex(4)}@example.test"
    with disposable_db.auth_engine.begin() as conn:
        conn.execute(
            text("SELECT mmm.register_pending_user_with_verification('P', :e, :e, 'h', :d)"),
            {"e": pending_email, "d": _digest()},
        )
        pending_uid = conn.execute(
            text("SELECT user_id FROM mmm.lookup_login_credential(:e)"),
            {"e": pending_email},
        ).scalar_one()
    with disposable_db.auth_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="AUTH_INVALID_CREDENTIALS"):
            conn.execute(
                text("SELECT * FROM mmm.create_user_session(:u, :d, 1)"),
                {"u": pending_uid, "d": _digest()},
            )

    # Active pointed-to owner cannot be suspended or ended (CFM-07).
    for fn in ("suspend_workspace_membership", "end_workspace_membership"):
        with disposable_db.app_engine.begin() as conn:
            with pytest.raises(DBAPIError, match="OWNER_MEMBERSHIP_CANNOT_BE_SUSPENDED_OR_ENDED"):
                conn.execute(
                    text(f"SELECT * FROM mmm.{fn}(:s, :ws, :m)"),
                    {"s": owner_sess, "ws": ws_id, "m": owner_mid},
                )

    # Cross-workspace isolation: second workspace owner cannot add member to WS1.
    other_uid, other_sess = _create_verified_user_and_session(disposable_db, "other")
    with disposable_db.app_engine.begin() as conn:
        ws2_id, _n, _st, _om = conn.execute(
            text("SELECT * FROM mmm.create_workspace_with_owner(:s, 'Other WS')"),
            {"s": other_sess},
        ).one()
    with disposable_db.app_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="PERMISSION_DENIED"):
            conn.execute(
                text("SELECT id FROM mmm.add_family_membership(:s, :w, :f, :wm, :u)"),
                {"s": other_sess, "w": wedding_id, "f": bride_fid, "wm": wm1, "u": member_uid},
            )
    # Cross-workspace composite FK violation (pairing WS2 membership with WS1 wedding).
    other_wm = _seed_workspace_membership(
        disposable_db, actor_uid=other_uid, ws_id=ws2_id, member_uid=member_uid
    )
    with disposable_db.admin_engine.begin() as conn:
        with pytest.raises(IntegrityError):
            conn.execute(
                text(
                    "INSERT INTO mmm.family_memberships "
                    "(workspace_id, workspace_membership_id, user_id, "
                    "wedding_id, family_id, status) "
                    "VALUES (:ws2, :wm, :u, :w1, :f1, 'ACTIVE')"
                ),
                {"ws2": ws2_id, "wm": other_wm, "u": member_uid, "w1": wedding_id, "f1": bride_fid},
            )

    # DFR-16: SUSPEND leaves fm1 ACTIVE, denies access, RESTORE re-enables with 0 new rows.
    with disposable_db.app_engine.begin() as conn:
        conn.execute(
            text("SELECT * FROM mmm.suspend_workspace_membership(:s, :ws, :m)"),
            {"s": owner_sess, "ws": ws_id, "m": wm1},
        )
    with disposable_db.admin_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT status FROM mmm.family_memberships WHERE id = :id"), {"id": fm1}
            ).scalar_one()
            == "ACTIVE"
        )
        assert (
            conn.execute(
                text("SELECT mmm.has_effective_family_access(:u, :w, :f)"),
                {"u": member_uid, "w": wedding_id, "f": bride_fid},
            ).scalar_one()
            is False
        )
    with disposable_db.app_engine.begin() as conn:
        conn.execute(
            text("SELECT * FROM mmm.restore_workspace_membership(:s, :ws, :m)"),
            {"s": owner_sess, "ws": ws_id, "m": wm1},
        )
    with disposable_db.admin_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT mmm.has_effective_family_access(:u, :w, :f)"),
                {"u": member_uid, "w": wedding_id, "f": bride_fid},
            ).scalar_one()
            is True
        )
        assert (
            conn.execute(
                text(
                    "SELECT count(*) FROM mmm.family_memberships "
                    "WHERE family_id = :f AND user_id = :u"
                ),
                {"f": bride_fid, "u": member_uid},
            ).scalar_one()
            == 1
        )

    # DFR-15 Option C: END leaves fm1 ACTIVE, denies access, permits rejoin on wm2/fm2.
    with disposable_db.app_engine.begin() as conn:
        conn.execute(
            text("SELECT * FROM mmm.end_workspace_membership(:s, :ws, :m)"),
            {"s": owner_sess, "ws": ws_id, "m": wm1},
        )
    with disposable_db.admin_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT status FROM mmm.family_memberships WHERE id = :id"), {"id": fm1}
            ).scalar_one()
            == "ACTIVE"
        )
        assert (
            conn.execute(
                text("SELECT mmm.has_effective_family_access(:u, :w, :f)"),
                {"u": member_uid, "w": wedding_id, "f": bride_fid},
            ).scalar_one()
            is False
        )
        assert (
            conn.execute(
                text(
                    "SELECT count(*) FROM mmm.family_membership_events "
                    "WHERE family_membership_id = :id AND event_type = 'ENDED'"
                ),
                {"id": fm1},
            ).scalar_one()
            == 0
        )

    # joined_at immutability & terminal ENDED guard on workspace_memberships.
    with disposable_db.admin_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="MEMBERSHIP_IDENTITY_IMMUTABLE"):
            conn.execute(
                text(
                    "UPDATE mmm.workspace_memberships "
                    "SET joined_at = joined_at - interval '1 day' WHERE id = :id"
                ),
                {"id": wm1},
            )
    with disposable_db.admin_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="MEMBERSHIP_PERIOD_ENDED"):
            conn.execute(
                text(
                    "UPDATE mmm.workspace_memberships "
                    "SET status = 'ACTIVE', ended_at = NULL WHERE id = :id"
                ),
                {"id": wm1},
            )
    # joined_at immutability on family_memberships.
    with disposable_db.admin_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="FAMILY_MEMBERSHIP_IDENTITY_IMMUTABLE"):
            conn.execute(
                text(
                    "UPDATE mmm.family_memberships "
                    "SET joined_at = joined_at - interval '1 day' WHERE id = :id"
                ),
                {"id": fm1},
            )

    # Rejoin creates wm2 & fm2; fm1 stays untouched/ACTIVE/linked to wm1; duplicate fails 23505.
    wm2 = _seed_workspace_membership(
        disposable_db,
        actor_uid=owner_uid,
        ws_id=ws_id,
        member_uid=member_uid,
        op_code="test.rejoin",
    )
    with disposable_db.app_engine.begin() as conn:
        fm2 = conn.execute(
            text("SELECT id FROM mmm.add_family_membership(:s, :w, :f, :wm, :u)"),
            {"s": owner_sess, "w": wedding_id, "f": bride_fid, "wm": wm2, "u": member_uid},
        ).scalar_one()
    assert fm2 != fm1
    with disposable_db.admin_engine.connect() as conn:
        fm1_status, fm1_wm = conn.execute(
            text(
                "SELECT status, workspace_membership_id FROM mmm.family_memberships WHERE id = :id"
            ),
            {"id": fm1},
        ).one()
        assert fm1_status == "ACTIVE" and fm1_wm == wm1
        assert (
            conn.execute(
                text("SELECT mmm.has_effective_family_access(:u, :w, :f)"),
                {"u": member_uid, "w": wedding_id, "f": bride_fid},
            ).scalar_one()
            is True
        )
    with disposable_db.app_engine.begin() as conn:
        with pytest.raises(IntegrityError):
            conn.execute(
                text("SELECT id FROM mmm.add_family_membership(:s, :w, :f, :wm, :u)"),
                {"s": owner_sess, "w": wedding_id, "f": bride_fid, "wm": wm2, "u": member_uid},
            )


def test_07_email_verified_at_check_all_5_states_and_update(disposable_db: DisposableDB) -> None:
    def _insert(status: str, verified: bool) -> UUID:
        email = f"chk-{secrets.token_hex(4)}@example.test"
        with disposable_db.admin_engine.begin() as conn:
            return conn.execute(
                text(
                    "INSERT INTO mmm.users "
                    "(display_name, email, normalized_email, password_hash, "
                    "account_status, email_verified_at) "
                    "VALUES ('C', :e, :e, 'h', :st, "
                    "CASE WHEN :ver THEN clock_timestamp() ELSE NULL END) RETURNING id"
                ),
                {"e": email, "st": status, "ver": verified},
            ).scalar_one()

    pending_id = _insert("PENDING_EMAIL", False)
    with pytest.raises(IntegrityError):
        _insert("PENDING_EMAIL", True)
    for st in ("ACTIVE", "SUSPENDED", "LOCKED", "DEACTIVATED"):
        _insert(st, True)
        with pytest.raises(IntegrityError):
            _insert(st, False)
    # Direct PENDING_EMAIL -> DEACTIVATED with NULL email_verified_at rejected (23514).
    with disposable_db.admin_engine.begin() as conn:
        with pytest.raises(IntegrityError):
            conn.execute(
                text("UPDATE mmm.users SET account_status = 'DEACTIVATED' WHERE id = :id"),
                {"id": pending_id},
            )


def test_08_concurrent_two_session_password_reset_vs_session_create(
    disposable_db: DisposableDB,
) -> None:
    email = f"race-{secrets.token_hex(4)}@example.test"
    verif = _digest()
    reset = _digest()
    with disposable_db.auth_engine.begin() as conn:
        conn.execute(
            text("SELECT mmm.register_pending_user_with_verification('R', :e, :e, 'h1', :d)"),
            {"e": email, "d": verif},
        )
        uid = conn.execute(
            text("SELECT user_id FROM mmm.complete_email_verification(:d)"),
            {"d": verif},
        ).scalar_one()
        conn.execute(
            text("SELECT mmm.issue_password_reset_challenge(:e, :d)"),
            {"e": email, "d": reset},
        )

    barrier = threading.Barrier(2)

    def do_reset() -> bool:
        with disposable_db.auth_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            barrier.wait(timeout=5.0)
            with conn.begin():
                return bool(
                    conn.execute(
                        text("SELECT mmm.complete_password_reset(:d, 'h2')"),
                        {"d": reset},
                    ).scalar_one()
                )

    def do_create() -> str:
        with disposable_db.auth_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            barrier.wait(timeout=5.0)
            try:
                with conn.begin():
                    conn.execute(
                        text("SELECT * FROM mmm.create_user_session(:u, :d, 1)"),
                        {"u": uid, "d": _digest()},
                    )
                return "created"
            except DBAPIError:
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_reset = pool.submit(do_reset)
        f_create = pool.submit(do_create)
        assert f_reset.result() is True
        assert f_create.result() in {"created", "rejected"}

    with disposable_db.admin_engine.connect() as conn:
        survivors = conn.execute(
            text(
                "SELECT count(*) FROM mmm.user_sessions "
                "WHERE user_id = :u AND credential_version = 1 AND revoked_at IS NULL"
            ),
            {"u": uid},
        ).scalar_one()
        assert survivors == 0


def test_09_deferred_end_family_membership_absent(disposable_db: DisposableDB) -> None:
    with disposable_db.admin_engine.connect() as conn:
        fn = conn.execute(
            text(
                "SELECT p.proname FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'mmm' AND p.proname = 'end_family_membership'"
            )
        ).all()
        assert fn == []


def test_10_concurrent_owner_suspend_vs_end_on_member(disposable_db: DisposableDB) -> None:
    (
        _owner_uid,
        owner_sess,
        ws_id,
        _owner_mid,
        _wedding_id,
        _bride_fid,
        _member_uid,
        wm_id,
        _fm_id,
    ) = _create_workspace_wedding_and_member(disposable_db)

    barrier = threading.Barrier(2)

    def run_op(fn_name: str) -> str:
        with disposable_db.app_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            barrier.wait(timeout=5.0)
            try:
                with conn.begin():
                    conn.execute(
                        text(f"SELECT * FROM mmm.{fn_name}(:s, :ws, :m)"),
                        {"s": owner_sess, "ws": ws_id, "m": wm_id},
                    )
                return f"{fn_name}:ok"
            except DBAPIError:
                return f"{fn_name}:rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_sus = pool.submit(run_op, "suspend_workspace_membership")
        f_end = pool.submit(run_op, "end_workspace_membership")
        r_sus, r_end = f_sus.result(), f_end.result()

    # END always succeeds (valid from ACTIVE or SUSPENDED); SUSPEND may win first or lose to END.
    assert r_end == "end_workspace_membership:ok"
    assert r_sus in {"suspend_workspace_membership:ok", "suspend_workspace_membership:rejected"}
    with disposable_db.admin_engine.connect() as conn:
        final_status = conn.execute(
            text("SELECT status FROM mmm.workspace_memberships WHERE id = :id"),
            {"id": wm_id},
        ).scalar_one()
        assert final_status == "ENDED"


def test_11_concurrent_competing_bride_and_groom_family_insert(
    disposable_db: DisposableDB,
) -> None:
    # Privileged test-only path (DFR-03 deferred; no runtime family create/deactivate RPC).
    owner_uid, owner_sess = _create_verified_user_and_session(disposable_db, "famrace")
    with disposable_db.app_engine.begin() as conn:
        ws_id, _n, _st, _om = conn.execute(
            text("SELECT * FROM mmm.create_workspace_with_owner(:s, 'Fam Race WS')"),
            {"s": owner_sess},
        ).one()
        wedding_id, _ws, _wst, _bf, _gf = conn.execute(
            text(
                "SELECT * FROM mmm.create_wedding_with_families("
                ":s, :ws, 'Fam Race Wedding', 'A', 'B', NULL, 'UTC')"
            ),
            {"s": owner_sess, "ws": ws_id},
        ).one()

    def _race_insert(type_a: str, type_b: str) -> list[str]:
        barrier = threading.Barrier(2)

        def try_insert(family_type: str) -> str:
            fid = uuid4()
            with disposable_db.admin_engine.connect().execution_options(
                isolation_level="READ COMMITTED"
            ) as conn:
                barrier.wait(timeout=5.0)
                try:
                    with conn.begin():
                        ctx_id = conn.execute(
                            text(
                                "INSERT INTO mmm.operation_contexts "
                                "(actor_user_id, operation_code, workspace_id, "
                                "target_type, target_id) "
                                "VALUES (:u, 'test.family_race', :ws, 'family', :f) "
                                "RETURNING context_id"
                            ),
                            {"u": owner_uid, "ws": ws_id, "f": fid},
                        ).scalar_one()
                        conn.execute(
                            text(
                                "INSERT INTO mmm.families "
                                "(id, wedding_id, family_type, display_name, "
                                "lifecycle_status, created_by_user_id) "
                                "VALUES (:f, :w, :ft, :dn, 'ACTIVE', :u)"
                            ),
                            {
                                "f": fid,
                                "w": wedding_id,
                                "ft": family_type,
                                "dn": f"Dup {family_type}",
                                "u": owner_uid,
                            },
                        )
                        conn.execute(
                            text("DELETE FROM mmm.operation_contexts WHERE context_id = :c"),
                            {"c": ctx_id},
                        )
                    return "inserted"
                except (IntegrityError, DBAPIError):
                    return "rejected"

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(try_insert, type_a)
            f2 = pool.submit(try_insert, type_b)
            return [f1.result(), f2.result()]

    # Competing simultaneous BRIDE + GROOM inserts against an ACTIVE wedding.
    assert _race_insert("BRIDE", "GROOM") == ["rejected", "rejected"]
    # Competing duplicate BRIDE vs BRIDE and GROOM vs GROOM inserts.
    assert _race_insert("BRIDE", "BRIDE") == ["rejected", "rejected"]
    assert _race_insert("GROOM", "GROOM") == ["rejected", "rejected"]

    with disposable_db.admin_engine.connect() as conn:
        counts = conn.execute(
            text(
                "SELECT family_type, count(*) FROM mmm.families "
                "WHERE wedding_id = :w AND lifecycle_status = 'ACTIVE' "
                "GROUP BY family_type ORDER BY family_type"
            ),
            {"w": wedding_id},
        ).all()
        assert counts == [("BRIDE", 1), ("GROOM", 1)]
        hist_count = conn.execute(
            text("SELECT count(*) FROM mmm.family_lifecycle_history WHERE wedding_id = :w"),
            {"w": wedding_id},
        ).scalar_one()
        assert hist_count == 2

    # Deferred trigger proof: activating a DRAFT wedding with BRIDE only (no GROOM) fails.
    draft_wid = uuid4()
    draft_bfid = uuid4()
    with pytest.raises(DBAPIError, match="ACTIVE_WEDDING_REQUIRES_BRIDE_AND_GROOM_FAMILIES"):
        with disposable_db.admin_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            with conn.begin():
                conn.execute(
                    text(
                        "INSERT INTO mmm.weddings "
                        "(id, workspace_id, display_name, timezone, "
                        "lifecycle_status, created_by_user_id) "
                        "VALUES (:w, :ws, 'Draft Wedding', 'UTC', 'DRAFT', :u)"
                    ),
                    {"w": draft_wid, "ws": ws_id, "u": owner_uid},
                )
                ctx_id = conn.execute(
                    text(
                        "INSERT INTO mmm.operation_contexts "
                        "(actor_user_id, operation_code, workspace_id, target_type, target_id) "
                        "VALUES (:u, 'test.draft_activate', :ws, 'family', :f) "
                        "RETURNING context_id"
                    ),
                    {"u": owner_uid, "ws": ws_id, "f": draft_bfid},
                ).scalar_one()
                conn.execute(
                    text(
                        "INSERT INTO mmm.families "
                        "(id, wedding_id, family_type, display_name, "
                        "lifecycle_status, created_by_user_id) "
                        "VALUES (:f, :w, 'BRIDE', 'Only Bride', 'ACTIVE', :u)"
                    ),
                    {"f": draft_bfid, "w": draft_wid, "u": owner_uid},
                )
                conn.execute(
                    text("DELETE FROM mmm.operation_contexts WHERE context_id = :c"),
                    {"c": ctx_id},
                )
                conn.execute(
                    text("UPDATE mmm.weddings SET lifecycle_status = 'ACTIVE' WHERE id = :w"),
                    {"w": draft_wid},
                )


def test_12_concurrent_duplicate_token_consumption(disposable_db: DisposableDB) -> None:
    email = f"tokrace-{secrets.token_hex(4)}@example.test"
    verif = _digest()
    reset = _digest()
    with disposable_db.auth_engine.begin() as conn:
        conn.execute(
            text("SELECT mmm.register_pending_user_with_verification('T', :e, :e, 'h1', :d)"),
            {"e": email, "d": verif},
        )

    v_barrier = threading.Barrier(2)

    def consume_verif() -> str:
        with disposable_db.auth_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            v_barrier.wait(timeout=5.0)
            try:
                with conn.begin():
                    conn.execute(
                        text("SELECT * FROM mmm.complete_email_verification(:d)"),
                        {"d": verif},
                    )
                return "ok"
            except DBAPIError:
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(consume_verif)
        f2 = pool.submit(consume_verif)
        v_results = sorted([f1.result(), f2.result()])
    assert v_results == ["ok", "rejected"]

    with disposable_db.auth_engine.begin() as conn:
        assert (
            conn.execute(
                text("SELECT mmm.issue_password_reset_challenge(:e, :d)"),
                {"e": email, "d": reset},
            ).scalar_one()
            is True
        )

    r_barrier = threading.Barrier(2)

    def consume_reset() -> str:
        with disposable_db.auth_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            r_barrier.wait(timeout=5.0)
            try:
                with conn.begin():
                    conn.execute(
                        text("SELECT mmm.complete_password_reset(:d, 'h2')"),
                        {"d": reset},
                    )
                return "ok"
            except DBAPIError:
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(consume_reset)
        f2 = pool.submit(consume_reset)
        r_results = sorted([f1.result(), f2.result()])
    assert r_results == ["ok", "rejected"]


def test_13_concurrent_logout_vs_business_operation(disposable_db: DisposableDB) -> None:
    _uid, sess = _create_verified_user_and_session(disposable_db, "logoutrace")
    barrier = threading.Barrier(2)

    def do_logout() -> bool:
        with disposable_db.auth_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            barrier.wait(timeout=5.0)
            with conn.begin():
                return bool(
                    conn.execute(
                        text("SELECT mmm.revoke_user_session(:d)"),
                        {"d": sess},
                    ).scalar_one()
                )

    def do_business() -> str:
        with disposable_db.app_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            barrier.wait(timeout=5.0)
            try:
                with conn.begin():
                    conn.execute(
                        text("SELECT * FROM mmm.create_workspace_with_owner(:d, 'Race WS')"),
                        {"d": sess},
                    )
                return "created"
            except DBAPIError:
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_out = pool.submit(do_logout)
        f_biz = pool.submit(do_business)
        assert f_out.result() is True
        assert f_biz.result() in {"created", "rejected"}

    # After logout completes, any subsequent business operation MUST fail closed.
    with disposable_db.app_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="AUTH_SESSION_EXPIRED"):
            conn.execute(
                text("SELECT * FROM mmm.create_workspace_with_owner(:d, 'After Logout')"),
                {"d": sess},
            )


def test_14_concurrent_dfr15_access_check_vs_end_membership(
    disposable_db: DisposableDB,
) -> None:
    (
        _owner_uid,
        owner_sess,
        ws_id,
        _owner_mid,
        wedding_id,
        bride_fid,
        member_uid,
        wm_id,
        fm_id,
    ) = _create_workspace_wedding_and_member(disposable_db)

    barrier = threading.Barrier(2)

    def check_access() -> bool:
        with disposable_db.admin_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            barrier.wait(timeout=5.0)
            with conn.begin():
                return bool(
                    conn.execute(
                        text("SELECT mmm.has_effective_family_access(:u, :w, :f)"),
                        {"u": member_uid, "w": wedding_id, "f": bride_fid},
                    ).scalar_one()
                )

    def end_wm() -> None:
        with disposable_db.app_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            barrier.wait(timeout=5.0)
            with conn.begin():
                conn.execute(
                    text("SELECT * FROM mmm.end_workspace_membership(:s, :ws, :m)"),
                    {"s": owner_sess, "ws": ws_id, "m": wm_id},
                )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_chk = pool.submit(check_access)
        f_end = pool.submit(end_wm)
        assert f_chk.result() in {True, False}
        f_end.result()

    # Post-commit: access MUST be denied and fm must remain ACTIVE with zero ENDED events.
    with disposable_db.admin_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT mmm.has_effective_family_access(:u, :w, :f)"),
                {"u": member_uid, "w": wedding_id, "f": bride_fid},
            ).scalar_one()
            is False
        )
        assert (
            conn.execute(
                text("SELECT status FROM mmm.family_memberships WHERE id = :id"),
                {"id": fm_id},
            ).scalar_one()
            == "ACTIVE"
        )
        assert (
            conn.execute(
                text(
                    "SELECT count(*) FROM mmm.family_membership_events "
                    "WHERE family_membership_id = :id AND event_type = 'ENDED'"
                ),
                {"id": fm_id},
            ).scalar_one()
            == 0
        )


def test_15_concurrent_dfr16_access_check_vs_suspend_membership(
    disposable_db: DisposableDB,
) -> None:
    (
        _owner_uid,
        owner_sess,
        ws_id,
        _owner_mid,
        wedding_id,
        bride_fid,
        member_uid,
        wm_id,
        fm_id,
    ) = _create_workspace_wedding_and_member(disposable_db)

    barrier = threading.Barrier(2)

    def check_access() -> bool:
        with disposable_db.admin_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            barrier.wait(timeout=5.0)
            with conn.begin():
                return bool(
                    conn.execute(
                        text("SELECT mmm.has_effective_family_access(:u, :w, :f)"),
                        {"u": member_uid, "w": wedding_id, "f": bride_fid},
                    ).scalar_one()
                )

    def suspend_wm() -> None:
        with disposable_db.app_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            barrier.wait(timeout=5.0)
            with conn.begin():
                conn.execute(
                    text("SELECT * FROM mmm.suspend_workspace_membership(:s, :ws, :m)"),
                    {"s": owner_sess, "ws": ws_id, "m": wm_id},
                )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_chk = pool.submit(check_access)
        f_sus = pool.submit(suspend_wm)
        assert f_chk.result() in {True, False}
        f_sus.result()

    # Post-commit: access MUST be denied and fm must remain ACTIVE.
    with disposable_db.admin_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT mmm.has_effective_family_access(:u, :w, :f)"),
                {"u": member_uid, "w": wedding_id, "f": bride_fid},
            ).scalar_one()
            is False
        )
        assert (
            conn.execute(
                text("SELECT status FROM mmm.family_memberships WHERE id = :id"),
                {"id": fm_id},
            ).scalar_one()
            == "ACTIVE"
        )


def test_16_operation_context_missing_leaked_and_rollback_atomicity(
    disposable_db: DisposableDB,
) -> None:
    owner_uid, owner_sess = _create_verified_user_and_session(disposable_db, "ctxtest")
    member_uid, _ = _create_verified_user_and_session(disposable_db, "ctxmem")
    with disposable_db.app_engine.begin() as conn:
        ws_id, _n, _st, _om = conn.execute(
            text("SELECT * FROM mmm.create_workspace_with_owner(:s, 'Ctx WS')"),
            {"s": owner_sess},
        ).one()

    # (a) Missing operation_context aborts history trigger.
    with disposable_db.admin_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="OPERATION_CONTEXT_REQUIRED"):
            conn.execute(
                text(
                    "INSERT INTO mmm.workspace_memberships (workspace_id, user_id, status) "
                    "VALUES (:ws, :u, 'ACTIVE')"
                ),
                {"ws": ws_id, "u": member_uid},
            )

    # (b) Leaked open operation_context fails deferred COMMIT trigger.
    with pytest.raises(DBAPIError, match="OPERATION_CONTEXT_LEAKED"):
        with disposable_db.admin_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO mmm.operation_contexts "
                    "(actor_user_id, operation_code, workspace_id, target_type, target_id) "
                    "VALUES (:u, 'test.leak', :ws, 'workspace', :ws)"
                ),
                {"u": owner_uid, "ws": ws_id},
            )

    # (c) Mid-operation rollback rolls back workspace, membership, history, context & last_seen_at.
    with disposable_db.admin_engine.connect() as conn:
        before_seen = conn.execute(
            text("SELECT last_seen_at FROM mmm.user_sessions WHERE user_id = :u"),
            {"u": owner_uid},
        ).scalar_one()
        before_ws = conn.execute(text("SELECT count(*) FROM mmm.workspaces")).scalar_one()

    time.sleep(0.05)
    with pytest.raises(RuntimeError, match="injected rollback"):
        with disposable_db.app_engine.begin() as conn:
            conn.execute(
                text("SELECT * FROM mmm.create_workspace_with_owner(:s, 'Rolled Back WS')"),
                {"s": owner_sess},
            )
            raise RuntimeError("injected rollback")

    with disposable_db.admin_engine.connect() as conn:
        after_seen = conn.execute(
            text("SELECT last_seen_at FROM mmm.user_sessions WHERE user_id = :u"),
            {"u": owner_uid},
        ).scalar_one()
        after_ws = conn.execute(text("SELECT count(*) FROM mmm.workspaces")).scalar_one()
        open_ctx = conn.execute(text("SELECT count(*) FROM mmm.operation_contexts")).scalar_one()
        assert after_seen == before_seen
        assert after_ws == before_ws
        assert open_ctx == 0


def test_17_live_db_layer_redaction(disposable_db: DisposableDB) -> None:
    email = f"redact-{secrets.token_hex(4)}@example.test"
    verif = _digest()
    sess = _digest()
    rotated = _digest()
    with disposable_db.auth_engine.begin() as conn:
        conn.execute(
            text("SELECT mmm.register_pending_user_with_verification('R', :e, :e, 'h', :d)"),
            {"e": email, "d": verif},
        )
        uid = conn.execute(
            text("SELECT user_id FROM mmm.complete_email_verification(:d)"),
            {"d": verif},
        ).scalar_one()
        created = conn.execute(
            text("SELECT * FROM mmm.create_user_session(:u, :d, 1)"),
            {"u": uid, "d": sess},
        )
        assert "secret_hash" not in created.keys()
        assert "password_hash" not in created.keys()
        resolved = conn.execute(
            text("SELECT * FROM mmm.resolve_user_session(:d)"),
            {"d": sess},
        )
        assert "secret_hash" not in resolved.keys()
        listed = conn.execute(
            text("SELECT * FROM mmm.list_user_sessions(:d)"),
            {"d": sess},
        )
        assert "secret_hash" not in listed.keys()
        rot = conn.execute(
            text("SELECT * FROM mmm.rotate_user_session(:o, :n, 1)"),
            {"o": sess, "n": rotated},
        )
        assert "secret_hash" not in rot.keys()

    # Invalid-digest error messages must never echo digest hex.
    bad = _digest()
    with disposable_db.auth_engine.begin() as conn:
        with pytest.raises(DBAPIError) as exc_info:
            conn.execute(text("SELECT * FROM mmm.resolve_user_session(:d)"), {"d": bad})
        assert bad.hex() not in str(exc_info.value).lower()


def test_18_concurrent_cfm07_current_owner_suspend_and_end_rejected(
    disposable_db: DisposableDB,
) -> None:
    # CFM-07: concurrent SUSPENDED and ENDED targeting the CURRENT workspace owner.
    _owner_uid, owner_sess = _create_verified_user_and_session(disposable_db, "ownercfm07")
    with disposable_db.app_engine.begin() as conn:
        ws_id, _name, _status, owner_mid = conn.execute(
            text("SELECT * FROM mmm.create_workspace_with_owner(:s, 'Owner CFM07 WS')"),
            {"s": owner_sess},
        ).one()

    with disposable_db.admin_engine.connect() as conn:
        before_owner_hist = conn.execute(
            text("SELECT count(*) FROM mmm.workspace_ownership_history WHERE workspace_id = :ws"),
            {"ws": ws_id},
        ).scalar_one()
        before_member_events = conn.execute(
            text(
                "SELECT count(*) FROM mmm.workspace_membership_events "
                "WHERE workspace_id = :ws AND membership_id = :m"
            ),
            {"ws": ws_id, "m": owner_mid},
        ).scalar_one()

    barrier = threading.Barrier(2)

    def attempt_owner_op(fn_name: str) -> str:
        with disposable_db.app_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            barrier.wait(timeout=5.0)
            try:
                with conn.begin():
                    conn.execute(
                        text(f"SELECT * FROM mmm.{fn_name}(:s, :ws, :m)"),
                        {"s": owner_sess, "ws": ws_id, "m": owner_mid},
                    )
                return "unexpectedly_succeeded"
            except DBAPIError as exc:
                if "OWNER_MEMBERSHIP_CANNOT_BE_SUSPENDED_OR_ENDED" in str(exc):
                    return "blocked"
                return str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_sus = pool.submit(attempt_owner_op, "suspend_workspace_membership")
        f_end = pool.submit(attempt_owner_op, "end_workspace_membership")
        assert f_sus.result() == "blocked"
        assert f_end.result() == "blocked"

    # Trigger-level defence in depth: direct privileged UPDATE on owner_mid also blocked.
    for target_status, sus_expr, end_expr in (
        ("SUSPENDED", "clock_timestamp()", "NULL"),
        ("ENDED", "NULL", "clock_timestamp()"),
    ):
        with disposable_db.admin_engine.begin() as conn:
            with pytest.raises(DBAPIError, match="OWNER_MEMBERSHIP_CANNOT_BE_SUSPENDED_OR_ENDED"):
                conn.execute(
                    text(
                        "UPDATE mmm.workspace_memberships "
                        f"SET status = :st, suspended_at = {sus_expr}, ended_at = {end_expr} "
                        "WHERE id = :m"
                    ),
                    {"st": target_status, "m": owner_mid},
                )

    # Owner pointer, workspace state, membership state, and history must remain unchanged.
    with disposable_db.admin_engine.connect() as conn:
        ws_status, ws_owner_ptr = conn.execute(
            text(
                "SELECT lifecycle_status, current_owner_membership_id "
                "FROM mmm.workspaces WHERE id = :ws"
            ),
            {"ws": ws_id},
        ).one()
        assert ws_status == "ACTIVE"
        assert ws_owner_ptr == owner_mid

        wm_status, wm_sus, wm_end = conn.execute(
            text(
                "SELECT status, suspended_at, ended_at FROM mmm.workspace_memberships WHERE id = :m"
            ),
            {"m": owner_mid},
        ).one()
        assert wm_status == "ACTIVE"
        assert wm_sus is None
        assert wm_end is None

        after_owner_hist = conn.execute(
            text("SELECT count(*) FROM mmm.workspace_ownership_history WHERE workspace_id = :ws"),
            {"ws": ws_id},
        ).scalar_one()
        after_member_events = conn.execute(
            text(
                "SELECT count(*) FROM mmm.workspace_membership_events "
                "WHERE workspace_id = :ws AND membership_id = :m"
            ),
            {"ws": ws_id, "m": owner_mid},
        ).scalar_one()
        assert after_owner_hist == before_owner_hist == 1
        assert after_member_events == before_member_events == 1


def test_19_concurrent_draft_wedding_complementary_bride_and_groom_insert(
    disposable_db: DisposableDB,
) -> None:
    # Complementary DFR-03 scenario (test-only privileged path; no runtime family RPC):
    # Starts from a DRAFT wedding with NEITHER family, concurrently inserts BRIDE and GROOM,
    # verifies both succeed, then activates the wedding and confirms deferred trigger passes.
    owner_uid, owner_sess = _create_verified_user_and_session(disposable_db, "draftcomp")
    with disposable_db.app_engine.begin() as conn:
        ws_id, _n, _st, _om = conn.execute(
            text("SELECT * FROM mmm.create_workspace_with_owner(:s, 'Draft Comp WS')"),
            {"s": owner_sess},
        ).one()

    draft_wid = uuid4()
    with disposable_db.admin_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO mmm.weddings "
                "(id, workspace_id, display_name, timezone, lifecycle_status, created_by_user_id) "
                "VALUES (:w, :ws, 'Empty Draft Wedding', 'UTC', 'DRAFT', :u)"
            ),
            {"w": draft_wid, "ws": ws_id, "u": owner_uid},
        )

    barrier = threading.Barrier(2)

    def insert_family(family_type: str) -> str:
        fid = uuid4()
        with disposable_db.admin_engine.connect().execution_options(
            isolation_level="READ COMMITTED"
        ) as conn:
            barrier.wait(timeout=5.0)
            with conn.begin():
                ctx_id = conn.execute(
                    text(
                        "INSERT INTO mmm.operation_contexts "
                        "(actor_user_id, operation_code, workspace_id, target_type, target_id) "
                        "VALUES (:u, 'test.draft_complementary_insert', :ws, 'family', :f) "
                        "RETURNING context_id"
                    ),
                    {"u": owner_uid, "ws": ws_id, "f": fid},
                ).scalar_one()
                conn.execute(
                    text(
                        "INSERT INTO mmm.families "
                        "(id, wedding_id, family_type, display_name, "
                        "lifecycle_status, created_by_user_id) "
                        "VALUES (:f, :w, :ft, :dn, 'ACTIVE', :u)"
                    ),
                    {
                        "f": fid,
                        "w": draft_wid,
                        "ft": family_type,
                        "dn": f"Draft {family_type}",
                        "u": owner_uid,
                    },
                )
                conn.execute(
                    text("DELETE FROM mmm.operation_contexts WHERE context_id = :c"),
                    {"c": ctx_id},
                )
        return "inserted"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_bride = pool.submit(insert_family, "BRIDE")
        f_groom = pool.submit(insert_family, "GROOM")
        assert f_bride.result() == "inserted"
        assert f_groom.result() == "inserted"

    # Activating the wedding now satisfies trg_check_wedding_families_w at COMMIT.
    with disposable_db.admin_engine.begin() as conn:
        conn.execute(
            text("UPDATE mmm.weddings SET lifecycle_status = 'ACTIVE' WHERE id = :w"),
            {"w": draft_wid},
        )

    with disposable_db.admin_engine.connect() as conn:
        final_status = conn.execute(
            text("SELECT lifecycle_status FROM mmm.weddings WHERE id = :w"),
            {"w": draft_wid},
        ).scalar_one()
        assert final_status == "ACTIVE"
        counts = conn.execute(
            text(
                "SELECT family_type, count(*) FROM mmm.families "
                "WHERE wedding_id = :w AND lifecycle_status = 'ACTIVE' "
                "GROUP BY family_type ORDER BY family_type"
            ),
            {"w": draft_wid},
        ).all()
        assert counts == [("BRIDE", 1), ("GROOM", 1)]
        hist_count = conn.execute(
            text(
                "SELECT count(*) FROM mmm.family_lifecycle_history "
                "WHERE wedding_id = :w AND event_type = 'CREATED'"
            ),
            {"w": draft_wid},
        ).scalar_one()
        assert hist_count == 2
