"""Harden session-revocation lock ordering (H-3) and revoke legacy RPC grants (M-2).

Revision ID: 0002b_harden_auth_locks_acls
Revises: 0002a_email_otp
Create Date: 2026-12-30

Forward-only hardening migration (does NOT modify 0001, 0002, 0002a, or reserved 0003):
1. H-3: Replaces `mmm.revoke_user_session(BYTEA, UUID)` and
   `mmm.revoke_all_user_sessions(BYTEA)` to enforce a strict user-row-first
   locking invariant:
       mmm.users (FOR UPDATE) -> mmm.user_sessions (ORDER BY id ASC FOR UPDATE)
   Eliminates the AB/BA SHARE->UPDATE deadlock cycles caused by calling
   `validate_session_for_operation(..., FALSE)` before acquiring `FOR UPDATE`
   on target session rows. (Callers should run list/read checks and revocation
   in separate transactions so `users FOR SHARE` is not upgraded in-tx.)
2. M-2: Revokes direct `EXECUTE` privilege from `mmm_auth_app` on the three
   superseded single-channel 0001 verification RPCs without dropping them, so
   `mmm.complete_email_verification_and_revoke_otps(BYTEA)` (owned by
   `mmm_auth_executor`) continues calling `mmm.complete_email_verification`
   internally.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002b_harden_auth_locks_acls"
down_revision: str | Sequence[str] | None = "0002a_email_otp"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LEGACY_SINGLE_CHANNEL_RPCS = (
    ("mmm.register_pending_user_with_verification(VARCHAR, VARCHAR, VARCHAR, TEXT, BYTEA)"),
    "mmm.issue_email_verification_challenge(VARCHAR, BYTEA)",
    "mmm.complete_email_verification(BYTEA)",
)


def upgrade() -> None:
    # Existing 0001 functions are owned by `mmm_auth_executor`, and migration role
    # memberships use `INHERIT FALSE`. Temporarily assume `mmm_auth_executor` inside
    # this transaction to replace the functions and revoke legacy grants, then switch
    # back to `mmm_schema_owner` so Alembic updates `mmm.alembic_version` normally.
    op.execute("SET LOCAL ROLE mmm_auth_executor")
    # 1. H-3: User-row-first deterministic lock ordering for targeted revocation.
    #    Invariant: mmm.users FOR UPDATE -> caller session FOR UPDATE -> target session FOR UPDATE.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION mmm.revoke_user_session(
            p_session_digest BYTEA,
            p_target_session_id UUID
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ;
            v_caller_sid UUID;
            v_uid UUID;
            v_u_status VARCHAR(20);
            v_u_verified TIMESTAMPTZ;
            v_u_cred_ver INTEGER;
            v_s_cred_ver INTEGER;
            v_s_idle TIMESTAMPTZ;
            v_s_abs TIMESTAMPTZ;
            v_s_revoked TIMESTAMPTZ;
            v_found UUID;
            v_target_revoked TIMESTAMPTZ;
        BEGIN
            IF p_session_digest IS NULL OR pg_catalog.octet_length(p_session_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_SESSION_EXPIRED' USING ERRCODE = '22023';
            END IF;

            SELECT s.id, s.user_id
              INTO v_caller_sid, v_uid
            FROM mmm.user_sessions AS s
            WHERE s.secret_hash = p_session_digest;

            IF v_caller_sid IS NULL THEN
                RAISE EXCEPTION 'AUTH_SESSION_EXPIRED' USING ERRCODE = 'P0001';
            END IF;

            -- User-row-first invariant: serialize per-user mutations before locking any session.
            SELECT u.account_status, u.email_verified_at, u.credential_version
              INTO v_u_status, v_u_verified, v_u_cred_ver
            FROM mmm.users AS u
            WHERE u.id = v_uid
            FOR UPDATE;

            SELECT s.credential_version, s.idle_expires_at, s.absolute_expires_at, s.revoked_at
              INTO v_s_cred_ver, v_s_idle, v_s_abs, v_s_revoked
            FROM mmm.user_sessions AS s
            WHERE s.id = v_caller_sid
            FOR UPDATE;

            v_now := pg_catalog.clock_timestamp();

            IF v_u_status <> 'ACTIVE'
               OR v_u_verified IS NULL
               OR v_s_revoked IS NOT NULL
               OR v_s_cred_ver <> v_u_cred_ver
               OR v_s_idle <= v_now
               OR v_s_abs <= v_now
               OR v_s_idle > v_s_abs THEN
                RAISE EXCEPTION 'AUTH_SESSION_EXPIRED' USING ERRCODE = 'P0001';
            END IF;

            -- Own sessions only (UDR-012 #10); other user's session returns FALSE (-> 404).
            SELECT s.id, s.revoked_at
              INTO v_found, v_target_revoked
            FROM mmm.user_sessions AS s
            WHERE s.id = p_target_session_id
              AND s.user_id = v_uid
            FOR UPDATE;

            IF v_found IS NULL THEN
                RETURN FALSE;
            END IF;

            IF v_target_revoked IS NULL THEN
                v_now := pg_catalog.clock_timestamp();
                UPDATE mmm.user_sessions AS s
                   SET revoked_at = v_now
                 WHERE s.id = v_found;
            END IF;

            RETURN TRUE;
        END;
        $$
        """
    )

    # 2. H-3: User-row-first deterministic lock ordering for revoke-all.
    #    Invariant: mmm.users FOR UPDATE -> all live user_sessions ORDER BY id ASC FOR UPDATE.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION mmm.revoke_all_user_sessions(
            p_session_digest BYTEA
        )
        RETURNS INTEGER
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ;
            v_caller_sid UUID;
            v_uid UUID;
            v_u_status VARCHAR(20);
            v_u_verified TIMESTAMPTZ;
            v_u_cred_ver INTEGER;
            v_s_cred_ver INTEGER;
            v_s_idle TIMESTAMPTZ;
            v_s_abs TIMESTAMPTZ;
            v_s_revoked TIMESTAMPTZ;
            v_count INTEGER;
        BEGIN
            IF p_session_digest IS NULL OR pg_catalog.octet_length(p_session_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_SESSION_EXPIRED' USING ERRCODE = '22023';
            END IF;

            SELECT s.id, s.user_id
              INTO v_caller_sid, v_uid
            FROM mmm.user_sessions AS s
            WHERE s.secret_hash = p_session_digest;

            IF v_caller_sid IS NULL THEN
                RAISE EXCEPTION 'AUTH_SESSION_EXPIRED' USING ERRCODE = 'P0001';
            END IF;

            -- User-row-first invariant: serialize per-user mutations before locking any session.
            SELECT u.account_status, u.email_verified_at, u.credential_version
              INTO v_u_status, v_u_verified, v_u_cred_ver
            FROM mmm.users AS u
            WHERE u.id = v_uid
            FOR UPDATE;

            -- Lock all live sessions in deterministic UUID order (includes caller if live).
            PERFORM 1
            FROM mmm.user_sessions AS s
            WHERE s.user_id = v_uid
              AND s.revoked_at IS NULL
            ORDER BY s.id ASC
            FOR UPDATE;

            SELECT s.credential_version, s.idle_expires_at, s.absolute_expires_at, s.revoked_at
              INTO v_s_cred_ver, v_s_idle, v_s_abs, v_s_revoked
            FROM mmm.user_sessions AS s
            WHERE s.id = v_caller_sid;

            v_now := pg_catalog.clock_timestamp();

            IF v_u_status <> 'ACTIVE'
               OR v_u_verified IS NULL
               OR v_s_revoked IS NOT NULL
               OR v_s_cred_ver <> v_u_cred_ver
               OR v_s_idle <= v_now
               OR v_s_abs <= v_now
               OR v_s_idle > v_s_abs THEN
                RAISE EXCEPTION 'AUTH_SESSION_EXPIRED' USING ERRCODE = 'P0001';
            END IF;

            UPDATE mmm.user_sessions AS s
               SET revoked_at = v_now
             WHERE s.user_id = v_uid
               AND s.revoked_at IS NULL;

            GET DIAGNOSTICS v_count = ROW_COUNT;
            RETURN v_count;
        END;
        $$
        """
    )

    # Re-assert least-privilege ACLs and ownership on replaced functions (INHERIT FALSE safe).
    for sig in (
        "mmm.revoke_user_session(BYTEA, UUID)",
        "mmm.revoke_all_user_sessions(BYTEA)",
    ):
        op.execute(f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC, mmm_app, mmm_auth_app")
        op.execute(f"GRANT EXECUTE ON FUNCTION {sig} TO mmm_auth_app")
        op.execute(f"ALTER FUNCTION {sig} OWNER TO mmm_auth_executor")

    # 3. M-2: Revoke obsolete direct EXECUTE grants on legacy single-channel 0001 RPCs.
    #    Keep functions intact so 0002a wrapper (owned by mmm_auth_executor) still calls
    #    mmm.complete_email_verification(BYTEA) internally.
    for sig in _LEGACY_SINGLE_CHANNEL_RPCS:
        op.execute(f"REVOKE EXECUTE ON FUNCTION {sig} FROM mmm_auth_app")

    # Return cleanly to mmm_schema_owner (do NOT use RESET ROLE, which would revert
    # all the way to mmm_migrator).
    op.execute("SET LOCAL ROLE mmm_schema_owner")


def downgrade() -> None:
    # Temporarily assume `mmm_auth_executor` (actual owner of 0001 auth functions).
    op.execute("SET LOCAL ROLE mmm_auth_executor")
    # Restore legacy 0001 direct EXECUTE grants to mmm_auth_app.
    for sig in _LEGACY_SINGLE_CHANNEL_RPCS:
        op.execute(f"GRANT EXECUTE ON FUNCTION {sig} TO mmm_auth_app")

    # Restore exact 0001 bodies for targeted revocation and revoke-all.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION mmm.revoke_user_session(
            p_session_digest BYTEA,
            p_target_session_id UUID
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_uid UUID;
            v_now TIMESTAMPTZ;
            v_found UUID;
            v_revoked TIMESTAMPTZ;
        BEGIN
            SELECT v.derived_user_id
              INTO v_uid
            FROM mmm.validate_session_for_operation(p_session_digest, FALSE) AS v;

            -- Own sessions only (UDR-012 #10); other user's session returns FALSE (-> 404).
            SELECT s.id, s.revoked_at
              INTO v_found, v_revoked
            FROM mmm.user_sessions AS s
            WHERE s.id = p_target_session_id
              AND s.user_id = v_uid
            FOR UPDATE;

            IF v_found IS NULL THEN
                RETURN FALSE;
            END IF;

            IF v_revoked IS NULL THEN
                v_now := pg_catalog.clock_timestamp();
                UPDATE mmm.user_sessions AS s
                   SET revoked_at = v_now
                 WHERE s.id = v_found;
            END IF;

            RETURN TRUE;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION mmm.revoke_all_user_sessions(
            p_session_digest BYTEA
        )
        RETURNS INTEGER
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_uid UUID;
            v_now TIMESTAMPTZ;
            v_count INTEGER;
        BEGIN
            SELECT v.derived_user_id
              INTO v_uid
            FROM mmm.validate_session_for_operation(p_session_digest, FALSE) AS v;

            PERFORM 1
            FROM mmm.user_sessions AS s
            WHERE s.user_id = v_uid
              AND s.revoked_at IS NULL
            ORDER BY s.id ASC
            FOR UPDATE;

            v_now := pg_catalog.clock_timestamp();
            UPDATE mmm.user_sessions AS s
               SET revoked_at = v_now
             WHERE s.user_id = v_uid
               AND s.revoked_at IS NULL;

            GET DIAGNOSTICS v_count = ROW_COUNT;
            RETURN v_count;
        END;
        $$
        """
    )

    for sig in (
        "mmm.revoke_user_session(BYTEA, UUID)",
        "mmm.revoke_all_user_sessions(BYTEA)",
    ):
        op.execute(f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC, mmm_app, mmm_auth_app")
        op.execute(f"GRANT EXECUTE ON FUNCTION {sig} TO mmm_auth_app")
        op.execute(f"ALTER FUNCTION {sig} OWNER TO mmm_auth_executor")

    op.execute("SET LOCAL ROLE mmm_schema_owner")
