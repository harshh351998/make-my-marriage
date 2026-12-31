"""Additive email OTP challenge table and verification RPCs (F1.2.1).

Revision ID: 0002a_email_otp
Revises: 0002_ws_wedding_family
Create Date: 2026-12-30

Preserves frozen migrations 0001_identity_auth and 0002_ws_wedding_family
and keeps 0003_authz_core reserved. Implements dual email verification
(24h link + 10m 6-digit keyed HMAC-SHA256 OTP) with atomic sibling revocation
and 5-attempt lockout per challenge.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002a_email_otp"
down_revision: str | None = "0002_ws_wedding_family"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. mmm.email_otp_challenges (separate from 0001 link challenge table)
    op.execute(
        """
        CREATE TABLE mmm.email_otp_challenges (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL,
            purpose VARCHAR(32) NOT NULL DEFAULT 'EMAIL_VERIFICATION',
            otp_hash BYTEA NOT NULL,
            attempt_count SMALLINT NOT NULL DEFAULT 0,
            max_attempts SMALLINT NOT NULL DEFAULT 5,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            expires_at TIMESTAMPTZ NOT NULL DEFAULT (clock_timestamp() + interval '10 minutes'),
            consumed_at TIMESTAMPTZ NULL,
            revoked_at TIMESTAMPTZ NULL,
            CONSTRAINT pk_email_otp_challenges PRIMARY KEY (id),
            CONSTRAINT fk_email_otp_challenges_user_id_users
                FOREIGN KEY (user_id) REFERENCES mmm.users (id) ON DELETE RESTRICT,
            CONSTRAINT ck_email_otp_challenges_purpose_valid
                CHECK (purpose IN ('EMAIL_VERIFICATION')),
            CONSTRAINT ck_email_otp_challenges_otp_hash_len_32
                CHECK (octet_length(otp_hash) = 32),
            CONSTRAINT ck_email_otp_challenges_max_attempts_eq_5
                CHECK (max_attempts = 5),
            CONSTRAINT ck_email_otp_challenges_attempt_count_range
                CHECK (attempt_count >= 0 AND attempt_count <= max_attempts),
            CONSTRAINT ck_email_otp_challenges_expires_gt_created
                CHECK (expires_at > created_at),
            CONSTRAINT ck_email_otp_challenges_not_consumed_and_revoked
                CHECK (NOT (consumed_at IS NOT NULL AND revoked_at IS NOT NULL))
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_email_otp_user_live
            ON mmm.email_otp_challenges (user_id, expires_at)
            WHERE consumed_at IS NULL AND revoked_at IS NULL
        """
    )

    # Zero direct runtime or PUBLIC table access.
    op.execute(
        """
        REVOKE ALL ON TABLE mmm.email_otp_challenges
        FROM PUBLIC, mmm_app, mmm_auth_app
        """
    )

    # Exact column-level grants for mmm_auth_executor only.
    op.execute(
        """
        GRANT SELECT (
            id, user_id, purpose, otp_hash, attempt_count, max_attempts,
            expires_at, consumed_at, revoked_at
        ) ON TABLE mmm.email_otp_challenges TO mmm_auth_executor;
        GRANT INSERT (
            id, user_id, purpose, otp_hash, attempt_count, max_attempts,
            created_at, expires_at, consumed_at, revoked_at
        ) ON TABLE mmm.email_otp_challenges TO mmm_auth_executor;
        GRANT UPDATE (attempt_count, consumed_at, revoked_at)
            ON TABLE mmm.email_otp_challenges TO mmm_auth_executor;
        """
    )

    # 2. Register pending user with BOTH 24h link challenge and 10m OTP challenge.
    op.execute(
        """
        CREATE FUNCTION mmm.register_pending_user_with_link_and_otp(
            p_user_id UUID,
            p_otp_challenge_id UUID,
            p_display_name VARCHAR(150),
            p_email VARCHAR(320),
            p_normalized_email VARCHAR(320),
            p_password_hash TEXT,
            p_link_digest BYTEA,
            p_otp_digest BYTEA
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ := pg_catalog.clock_timestamp();
            v_inserted_id UUID;
            v_norm VARCHAR(320);
        BEGIN
            IF p_user_id IS NULL OR p_otp_challenge_id IS NULL THEN
                RAISE EXCEPTION 'VALIDATION_ERROR' USING ERRCODE = '22023';
            END IF;
            IF p_link_digest IS NULL OR pg_catalog.octet_length(p_link_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_TOKEN_INVALID' USING ERRCODE = '22023';
            END IF;
            IF p_otp_digest IS NULL OR pg_catalog.octet_length(p_otp_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_OTP_INVALID' USING ERRCODE = '22023';
            END IF;
            v_norm := pg_catalog.lower(pg_catalog.btrim(p_normalized_email));
            IF v_norm IS NULL OR v_norm = '' OR v_norm <> p_normalized_email THEN
                RAISE EXCEPTION 'VALIDATION_ERROR' USING ERRCODE = '22023';
            END IF;

            INSERT INTO mmm.users (
                id, display_name, email, normalized_email, password_hash,
                account_status, credential_version, created_at, updated_at
            )
            VALUES (
                p_user_id,
                p_display_name,
                p_email,
                v_norm,
                p_password_hash,
                'PENDING_EMAIL',
                1,
                v_now,
                v_now
            )
            ON CONFLICT (normalized_email) WHERE account_status <> 'DEACTIVATED'
            DO NOTHING
            RETURNING id INTO v_inserted_id;

            IF v_inserted_id IS NULL THEN
                RETURN FALSE;
            END IF;

            INSERT INTO mmm.email_verification_challenges (
                id, user_id, token_hash, created_at, expires_at, consumed_at, revoked_at
            )
            VALUES (
                pg_catalog.gen_random_uuid(),
                v_inserted_id,
                p_link_digest,
                v_now,
                v_now + interval '24 hours',
                NULL,
                NULL
            );

            INSERT INTO mmm.email_otp_challenges (
                id, user_id, purpose, otp_hash, attempt_count, max_attempts,
                created_at, expires_at, consumed_at, revoked_at
            )
            VALUES (
                p_otp_challenge_id,
                v_inserted_id,
                'EMAIL_VERIFICATION',
                p_otp_digest,
                0,
                5,
                v_now,
                v_now + interval '10 minutes',
                NULL,
                NULL
            );

            RETURN TRUE;
        END;
        $$
        """
    )

    # 3. Lock eligible pending user for resend (enforces 60s DB cooldown on both tables).
    op.execute(
        """
        CREATE FUNCTION mmm.lock_pending_user_for_resend(
            p_normalized_email VARCHAR(320)
        )
        RETURNS TABLE (
            user_id UUID
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ := pg_catalog.clock_timestamp();
            v_norm VARCHAR(320);
            v_user_id UUID;
            v_status VARCHAR(20);
            v_recent_link BOOLEAN;
            v_recent_otp BOOLEAN;
        BEGIN
            v_norm := pg_catalog.lower(pg_catalog.btrim(p_normalized_email));
            IF v_norm IS NULL OR v_norm = '' THEN
                RETURN;
            END IF;

            SELECT u.id, u.account_status
              INTO v_user_id, v_status
            FROM mmm.users AS u
            WHERE u.normalized_email = v_norm
              AND u.account_status <> 'DEACTIVATED'
            FOR UPDATE;

            IF v_user_id IS NULL OR v_status <> 'PENDING_EMAIL' THEN
                RETURN;
            END IF;

            -- Cooldown check uses DB-fixed TTLs via expires_at (no created_at grant needed).
            SELECT EXISTS (
                SELECT 1
                FROM mmm.email_verification_challenges AS c
                WHERE c.user_id = v_user_id
                  AND c.consumed_at IS NULL
                  AND c.revoked_at IS NULL
                  AND c.expires_at > (v_now + interval '23 hours 59 minutes')
            ) INTO v_recent_link;

            SELECT EXISTS (
                SELECT 1
                FROM mmm.email_otp_challenges AS o
                WHERE o.user_id = v_user_id
                  AND o.purpose = 'EMAIL_VERIFICATION'
                  AND o.consumed_at IS NULL
                  AND o.revoked_at IS NULL
                  AND o.expires_at > (v_now + interval '9 minutes')
            ) INTO v_recent_otp;

            IF v_recent_link OR v_recent_otp THEN
                RETURN;
            END IF;

            RETURN QUERY SELECT v_user_id;
        END;
        $$
        """
    )

    # 4. Issue replacement link + OTP bundle atomically, revoking all prior live rows.
    op.execute(
        """
        CREATE FUNCTION mmm.issue_email_verification_bundle(
            p_user_id UUID,
            p_link_digest BYTEA,
            p_otp_challenge_id UUID,
            p_otp_digest BYTEA
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ := pg_catalog.clock_timestamp();
            v_status VARCHAR(20);
            v_recent_link BOOLEAN;
            v_recent_otp BOOLEAN;
        BEGIN
            IF p_user_id IS NULL OR p_otp_challenge_id IS NULL THEN
                RAISE EXCEPTION 'VALIDATION_ERROR' USING ERRCODE = '22023';
            END IF;
            IF p_link_digest IS NULL OR pg_catalog.octet_length(p_link_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_TOKEN_INVALID' USING ERRCODE = '22023';
            END IF;
            IF p_otp_digest IS NULL OR pg_catalog.octet_length(p_otp_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_OTP_INVALID' USING ERRCODE = '22023';
            END IF;

            SELECT u.account_status
              INTO v_status
            FROM mmm.users AS u
            WHERE u.id = p_user_id
            FOR UPDATE;

            IF v_status IS NULL OR v_status <> 'PENDING_EMAIL' THEN
                RETURN FALSE;
            END IF;

            SELECT EXISTS (
                SELECT 1
                FROM mmm.email_verification_challenges AS c
                WHERE c.user_id = p_user_id
                  AND c.consumed_at IS NULL
                  AND c.revoked_at IS NULL
                  AND c.expires_at > (v_now + interval '23 hours 59 minutes')
            ) INTO v_recent_link;

            SELECT EXISTS (
                SELECT 1
                FROM mmm.email_otp_challenges AS o
                WHERE o.user_id = p_user_id
                  AND o.purpose = 'EMAIL_VERIFICATION'
                  AND o.consumed_at IS NULL
                  AND o.revoked_at IS NULL
                  AND o.expires_at > (v_now + interval '9 minutes')
            ) INTO v_recent_otp;

            IF v_recent_link OR v_recent_otp THEN
                RETURN FALSE;
            END IF;

            UPDATE mmm.email_verification_challenges
               SET revoked_at = v_now
             WHERE user_id = p_user_id
               AND consumed_at IS NULL
               AND revoked_at IS NULL;

            UPDATE mmm.email_otp_challenges
               SET revoked_at = v_now
             WHERE user_id = p_user_id
               AND purpose = 'EMAIL_VERIFICATION'
               AND consumed_at IS NULL
               AND revoked_at IS NULL;

            INSERT INTO mmm.email_verification_challenges (
                id, user_id, token_hash, created_at, expires_at, consumed_at, revoked_at
            )
            VALUES (
                pg_catalog.gen_random_uuid(),
                p_user_id,
                p_link_digest,
                v_now,
                v_now + interval '24 hours',
                NULL,
                NULL
            );

            INSERT INTO mmm.email_otp_challenges (
                id, user_id, purpose, otp_hash, attempt_count, max_attempts,
                created_at, expires_at, consumed_at, revoked_at
            )
            VALUES (
                p_otp_challenge_id,
                p_user_id,
                'EMAIL_VERIFICATION',
                p_otp_digest,
                0,
                5,
                v_now,
                v_now + interval '10 minutes',
                NULL,
                NULL
            );

            RETURN TRUE;
        END;
        $$
        """
    )

    # 5. Wrapper around 0001 link verification so sibling OTP challenges are revoked atomically.
    op.execute(
        """
        CREATE FUNCTION mmm.complete_email_verification_and_revoke_otps(
            p_token_digest BYTEA
        )
        RETURNS TABLE (
            user_id UUID,
            account_status VARCHAR(20),
            email_verified_at TIMESTAMPTZ
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_uid UUID;
            v_status VARCHAR(20);
            v_verified TIMESTAMPTZ;
        BEGIN
            SELECT r.user_id, r.account_status, r.email_verified_at
              INTO v_uid, v_status, v_verified
            FROM mmm.complete_email_verification(p_token_digest) AS r;

            UPDATE mmm.email_otp_challenges AS o
               SET revoked_at = v_verified
             WHERE o.user_id = v_uid
               AND o.purpose = 'EMAIL_VERIFICATION'
               AND o.consumed_at IS NULL
               AND o.revoked_at IS NULL;

            RETURN QUERY SELECT v_uid, v_status, v_verified;
        END;
        $$
        """
    )

    # 6. Lock live email OTP challenge context for HMAC computation (never exposes otp_hash).
    op.execute(
        """
        CREATE FUNCTION mmm.get_live_email_otp_for_verify(
            p_normalized_email VARCHAR(320)
        )
        RETURNS TABLE (
            user_id UUID,
            challenge_id UUID
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ;
            v_norm VARCHAR(320);
            v_user_id UUID;
            v_status VARCHAR(20);
            v_verified TIMESTAMPTZ;
            v_challenge_id UUID;
        BEGIN
            v_norm := pg_catalog.lower(pg_catalog.btrim(p_normalized_email));
            IF v_norm IS NULL OR v_norm = '' THEN
                RETURN;
            END IF;

            -- Consistent lock order: users FOR UPDATE -> email_otp_challenges FOR UPDATE.
            SELECT u.id, u.account_status, u.email_verified_at
              INTO v_user_id, v_status, v_verified
            FROM mmm.users AS u
            WHERE u.normalized_email = v_norm
              AND u.account_status <> 'DEACTIVATED'
            FOR UPDATE;

            IF v_user_id IS NULL OR v_status <> 'PENDING_EMAIL' OR v_verified IS NOT NULL THEN
                RETURN;
            END IF;

            v_now := pg_catalog.clock_timestamp();

            SELECT o.id
              INTO v_challenge_id
            FROM mmm.email_otp_challenges AS o
            WHERE o.user_id = v_user_id
              AND o.purpose = 'EMAIL_VERIFICATION'
              AND o.consumed_at IS NULL
              AND o.revoked_at IS NULL
              AND o.expires_at > v_now
              AND o.attempt_count < o.max_attempts
            ORDER BY o.expires_at DESC
            LIMIT 1
            FOR UPDATE;

            IF v_challenge_id IS NULL THEN
                RETURN;
            END IF;

            RETURN QUERY SELECT v_user_id, v_challenge_id;
        END;
        $$
        """
    )

    # 7. Verify keyed HMAC digest atomically; returns FALSE on mismatch so attempt_count commits.
    op.execute(
        """
        CREATE FUNCTION mmm.verify_email_otp_attempt(
            p_user_id UUID,
            p_challenge_id UUID,
            p_otp_digest BYTEA
        )
        RETURNS TABLE (
            verified BOOLEAN,
            account_status VARCHAR(20),
            email_verified_at TIMESTAMPTZ
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ;
            v_u_status VARCHAR(20);
            v_u_verified TIMESTAMPTZ;
            v_o_hash BYTEA;
            v_o_attempts SMALLINT;
            v_o_max SMALLINT;
            v_o_expires TIMESTAMPTZ;
            v_o_consumed TIMESTAMPTZ;
            v_o_revoked TIMESTAMPTZ;
            v_new_attempts SMALLINT;
        BEGIN
            IF p_user_id IS NULL OR p_challenge_id IS NULL THEN
                RETURN QUERY SELECT FALSE, NULL::VARCHAR(20), NULL::TIMESTAMPTZ;
                RETURN;
            END IF;
            IF p_otp_digest IS NULL OR pg_catalog.octet_length(p_otp_digest) <> 32 THEN
                RETURN QUERY SELECT FALSE, NULL::VARCHAR(20), NULL::TIMESTAMPTZ;
                RETURN;
            END IF;

            -- Lock order: users FOR UPDATE -> email_otp_challenges FOR UPDATE.
            SELECT u.account_status, u.email_verified_at
              INTO v_u_status, v_u_verified
            FROM mmm.users AS u
            WHERE u.id = p_user_id
            FOR UPDATE;

            SELECT o.otp_hash, o.attempt_count, o.max_attempts,
                   o.expires_at, o.consumed_at, o.revoked_at
              INTO v_o_hash, v_o_attempts, v_o_max,
                   v_o_expires, v_o_consumed, v_o_revoked
            FROM mmm.email_otp_challenges AS o
            WHERE o.id = p_challenge_id
              AND o.user_id = p_user_id
              AND o.purpose = 'EMAIL_VERIFICATION'
            FOR UPDATE;

            v_now := pg_catalog.clock_timestamp();

            IF v_u_status IS NULL
               OR v_u_status <> 'PENDING_EMAIL'
               OR v_u_verified IS NOT NULL
               OR v_o_hash IS NULL
               OR v_o_consumed IS NOT NULL
               OR v_o_revoked IS NOT NULL
               OR v_o_expires <= v_now
               OR v_o_attempts >= v_o_max THEN
                RETURN QUERY SELECT FALSE, NULL::VARCHAR(20), NULL::TIMESTAMPTZ;
                RETURN;
            END IF;

            IF v_o_hash <> p_otp_digest THEN
                v_new_attempts := v_o_attempts + 1;
                UPDATE mmm.email_otp_challenges AS o
                   SET attempt_count = v_new_attempts,
                       revoked_at = CASE
                           WHEN v_new_attempts >= v_o_max THEN v_now
                           ELSE NULL
                       END
                 WHERE o.id = p_challenge_id;
                RETURN QUERY SELECT FALSE, NULL::VARCHAR(20), NULL::TIMESTAMPTZ;
                RETURN;
            END IF;

            -- Match: consume OTP, revoke sibling OTP & link challenges, activate user atomically.
            UPDATE mmm.email_otp_challenges AS o
               SET consumed_at = v_now
             WHERE o.id = p_challenge_id;

            UPDATE mmm.email_otp_challenges AS o
               SET revoked_at = v_now
             WHERE o.user_id = p_user_id
               AND o.id <> p_challenge_id
               AND o.consumed_at IS NULL
               AND o.revoked_at IS NULL;

            UPDATE mmm.email_verification_challenges AS c
               SET revoked_at = v_now
             WHERE c.user_id = p_user_id
               AND c.consumed_at IS NULL
               AND c.revoked_at IS NULL;

            UPDATE mmm.users AS u
               SET account_status = 'ACTIVE',
                   email_verified_at = v_now,
                   updated_at = v_now
             WHERE u.id = p_user_id;

            RETURN QUERY SELECT TRUE, 'ACTIVE'::VARCHAR(20), v_now;
        END;
        $$
        """
    )

    # Apply least-privilege EXECUTE ACLs BEFORE transferring ownership to mmm_auth_executor.
    otp_functions = [
        (
            "mmm.register_pending_user_with_link_and_otp("
            "UUID, UUID, VARCHAR, VARCHAR, VARCHAR, TEXT, BYTEA, BYTEA)"
        ),
        "mmm.lock_pending_user_for_resend(VARCHAR)",
        "mmm.issue_email_verification_bundle(UUID, BYTEA, UUID, BYTEA)",
        "mmm.complete_email_verification_and_revoke_otps(BYTEA)",
        "mmm.get_live_email_otp_for_verify(VARCHAR)",
        "mmm.verify_email_otp_attempt(UUID, UUID, BYTEA)",
    ]
    for sig in otp_functions:
        op.execute(f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC, mmm_app, mmm_auth_app")
        op.execute(f"GRANT EXECUTE ON FUNCTION {sig} TO mmm_auth_app")
        op.execute(f"ALTER FUNCTION {sig} OWNER TO mmm_auth_executor")


def downgrade() -> None:
    for sig in [
        "mmm.verify_email_otp_attempt(UUID, UUID, BYTEA)",
        "mmm.get_live_email_otp_for_verify(VARCHAR)",
        "mmm.complete_email_verification_and_revoke_otps(BYTEA)",
        "mmm.issue_email_verification_bundle(UUID, BYTEA, UUID, BYTEA)",
        "mmm.lock_pending_user_for_resend(VARCHAR)",
        (
            "mmm.register_pending_user_with_link_and_otp("
            "UUID, UUID, VARCHAR, VARCHAR, VARCHAR, TEXT, BYTEA, BYTEA)"
        ),
    ]:
        op.execute(f"DROP FUNCTION IF EXISTS {sig}")

    op.execute("DROP TABLE IF EXISTS mmm.email_otp_challenges")
