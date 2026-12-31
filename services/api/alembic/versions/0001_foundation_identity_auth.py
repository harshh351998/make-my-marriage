"""Foundation identity, sessions, challenges, and auth functions.

Revision ID: 0001_identity_auth
Revises:
Create Date: 2026-12-28

Implements Physical-Database-Design-v1.0.md sections 4.1, 5.1, 5.2, and 6
and Database-Bootstrap-and-Migration-Specification-v1.0.md section 7.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001_identity_auth"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Default privileges under mmm_schema_owner: zero automatic PUBLIC access.
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE mmm_schema_owner IN SCHEMA mmm "
        "REVOKE ALL ON TABLES FROM PUBLIC"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE mmm_schema_owner IN SCHEMA mmm "
        "REVOKE ALL ON SEQUENCES FROM PUBLIC"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE mmm_schema_owner IN SCHEMA mmm "
        "REVOKE ALL ON FUNCTIONS FROM PUBLIC"
    )

    # 1. mmm.users
    op.execute(
        """
        CREATE TABLE mmm.users (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            display_name VARCHAR(150) NOT NULL,
            email VARCHAR(320) NOT NULL,
            normalized_email VARCHAR(320) NOT NULL,
            password_hash TEXT NOT NULL,
            account_status VARCHAR(20) NOT NULL DEFAULT 'PENDING_EMAIL',
            email_verified_at TIMESTAMPTZ NULL,
            credential_version INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT pk_users PRIMARY KEY (id),
            CONSTRAINT ck_users_display_name_not_blank CHECK (btrim(display_name) <> ''),
            CONSTRAINT ck_users_normalized_email_canonical
                CHECK (normalized_email = lower(btrim(normalized_email))),
            CONSTRAINT ck_users_password_hash_not_empty CHECK (length(password_hash) > 0),
            CONSTRAINT ck_users_account_status_valid CHECK (
                account_status IN ('PENDING_EMAIL','ACTIVE','SUSPENDED','LOCKED','DEACTIVATED')
            ),
            CONSTRAINT ck_users_email_verified_status CHECK (
                (account_status = 'PENDING_EMAIL' AND email_verified_at IS NULL) OR
                (account_status IN ('ACTIVE','SUSPENDED','LOCKED','DEACTIVATED')
                    AND email_verified_at IS NOT NULL)
            ),
            CONSTRAINT ck_users_credential_version_positive CHECK (credential_version >= 1)
        )
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_users_active_normalized_email
            ON mmm.users (normalized_email)
            WHERE account_status <> 'DEACTIVATED'
        """
    )

    # 2. mmm.user_sessions (web cookie-only MVP; UDR-006)
    op.execute(
        """
        CREATE TABLE mmm.user_sessions (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL,
            secret_hash BYTEA NOT NULL,
            credential_version INTEGER NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            last_seen_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            idle_expires_at TIMESTAMPTZ NOT NULL DEFAULT (clock_timestamp() + interval '12 hours'),
            absolute_expires_at TIMESTAMPTZ NOT NULL
                DEFAULT (clock_timestamp() + interval '7 days'),
            revoked_at TIMESTAMPTZ NULL,
            CONSTRAINT pk_user_sessions PRIMARY KEY (id),
            CONSTRAINT fk_user_sessions_user_id_users
                FOREIGN KEY (user_id) REFERENCES mmm.users (id) ON DELETE RESTRICT,
            CONSTRAINT uq_user_sessions_secret_hash UNIQUE (secret_hash),
            CONSTRAINT ck_user_sessions_secret_hash_len_32
                CHECK (octet_length(secret_hash) = 32),
            CONSTRAINT ck_user_sessions_credential_version_positive
                CHECK (credential_version >= 1),
            CONSTRAINT ck_user_sessions_idle_lte_absolute
                CHECK (idle_expires_at <= absolute_expires_at),
            CONSTRAINT ck_user_sessions_absolute_gt_created
                CHECK (absolute_expires_at > created_at)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_user_sessions_user_live
            ON mmm.user_sessions (user_id, absolute_expires_at)
            WHERE revoked_at IS NULL
        """
    )

    # 3. mmm.email_verification_challenges
    op.execute(
        """
        CREATE TABLE mmm.email_verification_challenges (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL,
            token_hash BYTEA NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            expires_at TIMESTAMPTZ NOT NULL DEFAULT (clock_timestamp() + interval '24 hours'),
            consumed_at TIMESTAMPTZ NULL,
            revoked_at TIMESTAMPTZ NULL,
            CONSTRAINT pk_email_verification_challenges PRIMARY KEY (id),
            CONSTRAINT fk_email_verification_challenges_user_id_users
                FOREIGN KEY (user_id) REFERENCES mmm.users (id) ON DELETE RESTRICT,
            CONSTRAINT uq_email_verif_token_hash UNIQUE (token_hash),
            CONSTRAINT ck_email_verification_challenges_token_hash_len_32
                CHECK (octet_length(token_hash) = 32),
            CONSTRAINT ck_email_verification_challenges_expires_gt_created
                CHECK (expires_at > created_at),
            CONSTRAINT ck_email_verification_challenges_not_consumed_and_revoked
                CHECK (NOT (consumed_at IS NOT NULL AND revoked_at IS NOT NULL))
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_email_verif_user_live
            ON mmm.email_verification_challenges (user_id, expires_at)
            WHERE consumed_at IS NULL AND revoked_at IS NULL
        """
    )

    # 4. mmm.password_reset_challenges
    op.execute(
        """
        CREATE TABLE mmm.password_reset_challenges (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL,
            token_hash BYTEA NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            expires_at TIMESTAMPTZ NOT NULL DEFAULT (clock_timestamp() + interval '30 minutes'),
            consumed_at TIMESTAMPTZ NULL,
            revoked_at TIMESTAMPTZ NULL,
            CONSTRAINT pk_password_reset_challenges PRIMARY KEY (id),
            CONSTRAINT fk_password_reset_challenges_user_id_users
                FOREIGN KEY (user_id) REFERENCES mmm.users (id) ON DELETE RESTRICT,
            CONSTRAINT uq_pw_reset_token_hash UNIQUE (token_hash),
            CONSTRAINT ck_password_reset_challenges_token_hash_len_32
                CHECK (octet_length(token_hash) = 32),
            CONSTRAINT ck_password_reset_challenges_expires_gt_created
                CHECK (expires_at > created_at),
            CONSTRAINT ck_password_reset_challenges_not_consumed_and_revoked
                CHECK (NOT (consumed_at IS NOT NULL AND revoked_at IS NOT NULL))
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_pw_reset_user_live
            ON mmm.password_reset_challenges (user_id, expires_at)
            WHERE consumed_at IS NULL AND revoked_at IS NULL
        """
    )

    # Revoke PUBLIC access explicitly on all tables.
    op.execute(
        """
        REVOKE ALL ON TABLE
            mmm.users,
            mmm.user_sessions,
            mmm.email_verification_challenges,
            mmm.password_reset_challenges
        FROM PUBLIC, mmm_app, mmm_auth_app
        """
    )

    # Exact column-level grants per Physical-Database-Design-v1.0.md section 5.1.
    op.execute(
        """
        GRANT SELECT (
            id, email, normalized_email, password_hash,
            account_status, email_verified_at, credential_version
        ) ON TABLE mmm.users TO mmm_auth_executor;
        GRANT INSERT (
            id, display_name, email, normalized_email, password_hash,
            account_status, credential_version, created_at, updated_at
        ) ON TABLE mmm.users TO mmm_auth_executor;
        GRANT UPDATE (
            password_hash, account_status, email_verified_at, credential_version, updated_at
        ) ON TABLE mmm.users TO mmm_auth_executor;

        GRANT SELECT (id, account_status, email_verified_at)
            ON TABLE mmm.users TO mmm_operation_executor;
        GRANT SELECT (id, account_status, email_verified_at)
            ON TABLE mmm.users TO mmm_history_writer;

        GRANT SELECT (
            id, user_id, secret_hash, credential_version, created_at,
            last_seen_at, idle_expires_at, absolute_expires_at, revoked_at
        ) ON TABLE mmm.user_sessions TO mmm_auth_executor;
        GRANT INSERT (
            id, user_id, secret_hash, credential_version, created_at,
            last_seen_at, idle_expires_at, absolute_expires_at, revoked_at
        ) ON TABLE mmm.user_sessions TO mmm_auth_executor;
        GRANT UPDATE (last_seen_at, idle_expires_at, revoked_at)
            ON TABLE mmm.user_sessions TO mmm_auth_executor;

        GRANT SELECT (id, user_id, token_hash, expires_at, consumed_at, revoked_at)
            ON TABLE mmm.email_verification_challenges TO mmm_auth_executor;
        GRANT INSERT (id, user_id, token_hash, created_at, expires_at, consumed_at, revoked_at)
            ON TABLE mmm.email_verification_challenges TO mmm_auth_executor;
        GRANT UPDATE (consumed_at, revoked_at)
            ON TABLE mmm.email_verification_challenges TO mmm_auth_executor;

        GRANT SELECT (id, user_id, token_hash, expires_at, consumed_at, revoked_at)
            ON TABLE mmm.password_reset_challenges TO mmm_auth_executor;
        GRANT INSERT (id, user_id, token_hash, created_at, expires_at, consumed_at, revoked_at)
            ON TABLE mmm.password_reset_challenges TO mmm_auth_executor;
        GRANT UPDATE (consumed_at, revoked_at)
            ON TABLE mmm.password_reset_challenges TO mmm_auth_executor;
        """
    )

    # SECURITY DEFINER auth/session functions (owned by mmm_auth_executor).
    # All functions enforce fixed search_path and DB-controlled clock_timestamp().

    op.execute(
        """
        CREATE FUNCTION mmm.register_pending_user_with_verification(
            p_display_name VARCHAR(150),
            p_email VARCHAR(320),
            p_normalized_email VARCHAR(320),
            p_password_hash TEXT,
            p_token_digest BYTEA
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ := pg_catalog.clock_timestamp();
            v_user_id UUID;
            v_norm VARCHAR(320);
        BEGIN
            IF p_token_digest IS NULL OR pg_catalog.octet_length(p_token_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_TOKEN_INVALID' USING ERRCODE = '22023';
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
                pg_catalog.gen_random_uuid(),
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
            RETURNING id INTO v_user_id;

            IF v_user_id IS NULL THEN
                RETURN FALSE;
            END IF;

            INSERT INTO mmm.email_verification_challenges (
                id, user_id, token_hash, created_at, expires_at, consumed_at, revoked_at
            )
            VALUES (
                pg_catalog.gen_random_uuid(),
                v_user_id,
                p_token_digest,
                v_now,
                v_now + interval '24 hours',
                NULL,
                NULL
            );

            RETURN TRUE;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.lookup_login_credential(
            p_normalized_email VARCHAR(320)
        )
        RETURNS TABLE (
            user_id UUID,
            password_hash TEXT,
            account_status VARCHAR(20),
            email_verified_at TIMESTAMPTZ,
            credential_version INTEGER
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        BEGIN
            RETURN QUERY
            SELECT
                u.id,
                u.password_hash,
                u.account_status,
                u.email_verified_at,
                u.credential_version
            FROM mmm.users AS u
            WHERE u.normalized_email = pg_catalog.lower(pg_catalog.btrim(p_normalized_email))
              AND u.account_status <> 'DEACTIVATED'
            LIMIT 1;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.issue_email_verification_challenge(
            p_normalized_email VARCHAR(320),
            p_token_digest BYTEA
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ := pg_catalog.clock_timestamp();
            v_norm VARCHAR(320);
            v_user_id UUID;
            v_status VARCHAR(20);
            v_recent_exists BOOLEAN;
        BEGIN
            IF p_token_digest IS NULL OR pg_catalog.octet_length(p_token_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_TOKEN_INVALID' USING ERRCODE = '22023';
            END IF;
            v_norm := pg_catalog.lower(pg_catalog.btrim(p_normalized_email));

            SELECT u.id, u.account_status
              INTO v_user_id, v_status
            FROM mmm.users AS u
            WHERE u.normalized_email = v_norm
              AND u.account_status <> 'DEACTIVATED'
            FOR UPDATE;

            IF v_user_id IS NULL OR v_status <> 'PENDING_EMAIL' THEN
                RETURN FALSE;
            END IF;

            -- Cooldown check uses DB-fixed 24h TTL via expires_at (no extra created_at grant).
            SELECT EXISTS (
                SELECT 1
                FROM mmm.email_verification_challenges AS c
                WHERE c.user_id = v_user_id
                  AND c.consumed_at IS NULL
                  AND c.revoked_at IS NULL
                  AND c.expires_at > (v_now + interval '23 hours 59 minutes')
            ) INTO v_recent_exists;

            IF v_recent_exists THEN
                RETURN FALSE;
            END IF;

            UPDATE mmm.email_verification_challenges
               SET revoked_at = v_now
             WHERE user_id = v_user_id
               AND consumed_at IS NULL
               AND revoked_at IS NULL;

            INSERT INTO mmm.email_verification_challenges (
                id, user_id, token_hash, created_at, expires_at, consumed_at, revoked_at
            )
            VALUES (
                pg_catalog.gen_random_uuid(),
                v_user_id,
                p_token_digest,
                v_now,
                v_now + interval '24 hours',
                NULL,
                NULL
            );

            RETURN TRUE;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.complete_email_verification(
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
            v_now TIMESTAMPTZ;
            v_user_id UUID;
            v_challenge_id UUID;
            v_u_status VARCHAR(20);
            v_u_verified TIMESTAMPTZ;
            v_c_expires TIMESTAMPTZ;
            v_c_consumed TIMESTAMPTZ;
            v_c_revoked TIMESTAMPTZ;
        BEGIN
            IF p_token_digest IS NULL OR pg_catalog.octet_length(p_token_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_TOKEN_INVALID' USING ERRCODE = '22023';
            END IF;

            SELECT c.id, c.user_id
              INTO v_challenge_id, v_user_id
            FROM mmm.email_verification_challenges AS c
            WHERE c.token_hash = p_token_digest;

            IF v_challenge_id IS NULL THEN
                RAISE EXCEPTION 'AUTH_TOKEN_INVALID' USING ERRCODE = 'P0001';
            END IF;

            -- Lock order: users FOR UPDATE -> challenge FOR UPDATE.
            SELECT u.account_status, u.email_verified_at
              INTO v_u_status, v_u_verified
            FROM mmm.users AS u
            WHERE u.id = v_user_id
            FOR UPDATE;

            SELECT c.expires_at, c.consumed_at, c.revoked_at
              INTO v_c_expires, v_c_consumed, v_c_revoked
            FROM mmm.email_verification_challenges AS c
            WHERE c.id = v_challenge_id
            FOR UPDATE;

            v_now := pg_catalog.clock_timestamp();

            IF v_u_status <> 'PENDING_EMAIL'
               OR v_u_verified IS NOT NULL
               OR v_c_consumed IS NOT NULL
               OR v_c_revoked IS NOT NULL
               OR v_c_expires <= v_now THEN
                RAISE EXCEPTION 'AUTH_TOKEN_INVALID' USING ERRCODE = 'P0001';
            END IF;

            UPDATE mmm.email_verification_challenges AS c
               SET consumed_at = v_now
             WHERE c.id = v_challenge_id;

            UPDATE mmm.email_verification_challenges AS c
               SET revoked_at = v_now
             WHERE c.user_id = v_user_id
               AND c.id <> v_challenge_id
               AND c.consumed_at IS NULL
               AND c.revoked_at IS NULL;

            UPDATE mmm.users AS u
               SET account_status = 'ACTIVE',
                   email_verified_at = v_now,
                   updated_at = v_now
             WHERE u.id = v_user_id;

            RETURN QUERY SELECT v_user_id, 'ACTIVE'::VARCHAR(20), v_now;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.create_user_session(
            p_verified_user_id UUID,
            p_session_digest BYTEA,
            p_expected_credential_version INTEGER
        )
        RETURNS TABLE (
            id UUID,
            user_id UUID,
            created_at TIMESTAMPTZ,
            last_seen_at TIMESTAMPTZ,
            idle_expires_at TIMESTAMPTZ,
            absolute_expires_at TIMESTAMPTZ
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ;
            v_session_id UUID;
            v_idle TIMESTAMPTZ;
            v_abs TIMESTAMPTZ;
            v_status VARCHAR(20);
            v_verified TIMESTAMPTZ;
            v_cred_ver INTEGER;
        BEGIN
            IF p_session_digest IS NULL OR pg_catalog.octet_length(p_session_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_TOKEN_INVALID' USING ERRCODE = '22023';
            END IF;

            SELECT u.account_status, u.email_verified_at, u.credential_version
              INTO v_status, v_verified, v_cred_ver
            FROM mmm.users AS u
            WHERE u.id = p_verified_user_id
            FOR SHARE;

            IF v_status IS NULL
               OR v_status <> 'ACTIVE'
               OR v_verified IS NULL
               OR v_cred_ver <> p_expected_credential_version THEN
                RAISE EXCEPTION 'AUTH_INVALID_CREDENTIALS' USING ERRCODE = 'P0001';
            END IF;

            v_now := pg_catalog.clock_timestamp();
            v_session_id := pg_catalog.gen_random_uuid();
            v_idle := v_now + interval '12 hours';
            v_abs := v_now + interval '7 days';

            INSERT INTO mmm.user_sessions (
                id, user_id, secret_hash, credential_version, created_at,
                last_seen_at, idle_expires_at, absolute_expires_at, revoked_at
            )
            VALUES (
                v_session_id, p_verified_user_id, p_session_digest, v_cred_ver, v_now,
                v_now, v_idle, v_abs, NULL
            );

            RETURN QUERY SELECT v_session_id, p_verified_user_id, v_now, v_now, v_idle, v_abs;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.validate_session_for_operation(
            p_session_digest BYTEA,
            p_refresh_idle BOOLEAN DEFAULT FALSE
        )
        RETURNS TABLE (
            derived_user_id UUID,
            account_status VARCHAR(20),
            email_verified_at TIMESTAMPTZ,
            session_id UUID
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ;
            v_user_id UUID;
            v_session_id UUID;
            v_u_status VARCHAR(20);
            v_u_verified TIMESTAMPTZ;
            v_u_cred_ver INTEGER;
            v_s_cred_ver INTEGER;
            v_s_idle TIMESTAMPTZ;
            v_s_abs TIMESTAMPTZ;
            v_s_revoked TIMESTAMPTZ;
        BEGIN
            IF p_session_digest IS NULL OR pg_catalog.octet_length(p_session_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_SESSION_EXPIRED' USING ERRCODE = '22023';
            END IF;

            SELECT s.id, s.user_id
              INTO v_session_id, v_user_id
            FROM mmm.user_sessions AS s
            WHERE s.secret_hash = p_session_digest;

            IF v_session_id IS NULL THEN
                RAISE EXCEPTION 'AUTH_SESSION_EXPIRED' USING ERRCODE = 'P0001';
            END IF;

            -- Lock order: users FOR SHARE -> user_sessions (FOR UPDATE if refreshing, else SHARE).
            SELECT u.account_status, u.email_verified_at, u.credential_version
              INTO v_u_status, v_u_verified, v_u_cred_ver
            FROM mmm.users AS u
            WHERE u.id = v_user_id
            FOR SHARE;

            IF p_refresh_idle THEN
                SELECT s.credential_version, s.idle_expires_at, s.absolute_expires_at, s.revoked_at
                  INTO v_s_cred_ver, v_s_idle, v_s_abs, v_s_revoked
                FROM mmm.user_sessions AS s
                WHERE s.id = v_session_id
                FOR UPDATE;
            ELSE
                SELECT s.credential_version, s.idle_expires_at, s.absolute_expires_at, s.revoked_at
                  INTO v_s_cred_ver, v_s_idle, v_s_abs, v_s_revoked
                FROM mmm.user_sessions AS s
                WHERE s.id = v_session_id
                FOR SHARE;
            END IF;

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

            IF p_refresh_idle THEN
                UPDATE mmm.user_sessions AS s
                   SET last_seen_at = v_now,
                       idle_expires_at = LEAST(v_now + interval '12 hours', v_s_abs)
                 WHERE s.id = v_session_id;
            END IF;

            RETURN QUERY SELECT v_user_id, v_u_status, v_u_verified, v_session_id;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.resolve_user_session(
            p_session_digest BYTEA
        )
        RETURNS TABLE (
            session_id UUID,
            user_id UUID,
            account_status VARCHAR(20),
            email_verified_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ,
            last_seen_at TIMESTAMPTZ,
            idle_expires_at TIMESTAMPTZ,
            absolute_expires_at TIMESTAMPTZ
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_uid UUID;
            v_status VARCHAR(20);
            v_verified TIMESTAMPTZ;
            v_sid UUID;
        BEGIN
            SELECT v.derived_user_id, v.account_status, v.email_verified_at, v.session_id
              INTO v_uid, v_status, v_verified, v_sid
            FROM mmm.validate_session_for_operation(p_session_digest, TRUE) AS v;

            RETURN QUERY
            SELECT
                s.id, s.user_id, v_status, v_verified,
                s.created_at, s.last_seen_at, s.idle_expires_at, s.absolute_expires_at
            FROM mmm.user_sessions AS s
            WHERE s.id = v_sid;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.list_user_sessions(
            p_session_digest BYTEA
        )
        RETURNS TABLE (
            id UUID,
            created_at TIMESTAMPTZ,
            last_seen_at TIMESTAMPTZ,
            idle_expires_at TIMESTAMPTZ,
            absolute_expires_at TIMESTAMPTZ,
            is_current BOOLEAN
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ;
            v_uid UUID;
            v_sid UUID;
        BEGIN
            SELECT v.derived_user_id, v.session_id
              INTO v_uid, v_sid
            FROM mmm.validate_session_for_operation(p_session_digest, FALSE) AS v;

            v_now := pg_catalog.clock_timestamp();

            RETURN QUERY
            SELECT
                s.id,
                s.created_at,
                s.last_seen_at,
                s.idle_expires_at,
                s.absolute_expires_at,
                (s.id = v_sid) AS is_current
            FROM mmm.user_sessions AS s
            WHERE s.user_id = v_uid
              AND s.revoked_at IS NULL
              AND s.idle_expires_at > v_now
              AND s.absolute_expires_at > v_now
            ORDER BY s.created_at DESC;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.revoke_user_session(
            p_session_digest BYTEA
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_user_id UUID;
            v_session_id UUID;
            v_revoked TIMESTAMPTZ;
            v_now TIMESTAMPTZ;
        BEGIN
            IF p_session_digest IS NULL OR pg_catalog.octet_length(p_session_digest) <> 32 THEN
                RETURN FALSE;
            END IF;

            SELECT s.id, s.user_id
              INTO v_session_id, v_user_id
            FROM mmm.user_sessions AS s
            WHERE s.secret_hash = p_session_digest;

            IF v_session_id IS NULL THEN
                RETURN FALSE;
            END IF;

            -- Lock order: users FOR SHARE -> user_sessions FOR UPDATE.
            PERFORM 1 FROM mmm.users WHERE id = v_user_id FOR SHARE;

            SELECT s.revoked_at INTO v_revoked
            FROM mmm.user_sessions AS s
            WHERE s.id = v_session_id
            FOR UPDATE;

            IF v_revoked IS NOT NULL THEN
                RETURN FALSE;
            END IF;

            v_now := pg_catalog.clock_timestamp();
            UPDATE mmm.user_sessions
               SET revoked_at = v_now
             WHERE id = v_session_id;

            RETURN TRUE;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.revoke_user_session(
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
                UPDATE mmm.user_sessions
                   SET revoked_at = v_now
                 WHERE id = v_found;
            END IF;

            RETURN TRUE;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.revoke_all_user_sessions(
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
            UPDATE mmm.user_sessions
               SET revoked_at = v_now
             WHERE user_id = v_uid
               AND revoked_at IS NULL;

            GET DIAGNOSTICS v_count = ROW_COUNT;
            RETURN v_count;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.rotate_user_session(
            p_old_digest BYTEA,
            p_new_digest BYTEA,
            p_expected_credential_version INTEGER
        )
        RETURNS TABLE (
            id UUID,
            user_id UUID,
            created_at TIMESTAMPTZ,
            last_seen_at TIMESTAMPTZ,
            idle_expires_at TIMESTAMPTZ,
            absolute_expires_at TIMESTAMPTZ
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_uid UUID;
            v_old_sid UUID;
            v_new_sid UUID;
            v_u_cred_ver INTEGER;
            v_now TIMESTAMPTZ;
            v_idle TIMESTAMPTZ;
            v_abs TIMESTAMPTZ;
        BEGIN
            IF p_new_digest IS NULL OR pg_catalog.octet_length(p_new_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_TOKEN_INVALID' USING ERRCODE = '22023';
            END IF;

            SELECT v.derived_user_id, v.session_id
              INTO v_uid, v_old_sid
            FROM mmm.validate_session_for_operation(p_old_digest, TRUE) AS v;

            SELECT u.credential_version INTO v_u_cred_ver
            FROM mmm.users AS u
            WHERE u.id = v_uid;

            IF v_u_cred_ver <> p_expected_credential_version THEN
                RAISE EXCEPTION 'AUTH_SESSION_EXPIRED' USING ERRCODE = 'P0001';
            END IF;

            v_now := pg_catalog.clock_timestamp();
            v_new_sid := pg_catalog.gen_random_uuid();
            v_idle := v_now + interval '12 hours';
            v_abs := v_now + interval '7 days';

            UPDATE mmm.user_sessions AS s
               SET revoked_at = v_now
             WHERE s.id = v_old_sid;

            INSERT INTO mmm.user_sessions (
                id, user_id, secret_hash, credential_version, created_at,
                last_seen_at, idle_expires_at, absolute_expires_at, revoked_at
            )
            VALUES (
                v_new_sid, v_uid, p_new_digest, v_u_cred_ver, v_now,
                v_now, v_idle, v_abs, NULL
            );

            RETURN QUERY SELECT v_new_sid, v_uid, v_now, v_now, v_idle, v_abs;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.issue_password_reset_challenge(
            p_normalized_email VARCHAR(320),
            p_token_digest BYTEA
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ := pg_catalog.clock_timestamp();
            v_norm VARCHAR(320);
            v_user_id UUID;
            v_status VARCHAR(20);
            v_verified TIMESTAMPTZ;
            v_recent_exists BOOLEAN;
        BEGIN
            IF p_token_digest IS NULL OR pg_catalog.octet_length(p_token_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_TOKEN_INVALID' USING ERRCODE = '22023';
            END IF;
            v_norm := pg_catalog.lower(pg_catalog.btrim(p_normalized_email));

            SELECT u.id, u.account_status, u.email_verified_at
              INTO v_user_id, v_status, v_verified
            FROM mmm.users AS u
            WHERE u.normalized_email = v_norm
              AND u.account_status <> 'DEACTIVATED'
            FOR UPDATE;

            -- Password reset is restricted to ACTIVE verified accounts (UDR-005).
            IF v_user_id IS NULL OR v_status <> 'ACTIVE' OR v_verified IS NULL THEN
                RETURN FALSE;
            END IF;

            -- Cooldown check uses DB-fixed 30m TTL via expires_at (no extra created_at grant).
            SELECT EXISTS (
                SELECT 1
                FROM mmm.password_reset_challenges AS c
                WHERE c.user_id = v_user_id
                  AND c.consumed_at IS NULL
                  AND c.revoked_at IS NULL
                  AND c.expires_at > (v_now + interval '29 minutes')
            ) INTO v_recent_exists;

            IF v_recent_exists THEN
                RETURN FALSE;
            END IF;

            UPDATE mmm.password_reset_challenges
               SET revoked_at = v_now
             WHERE user_id = v_user_id
               AND consumed_at IS NULL
               AND revoked_at IS NULL;

            INSERT INTO mmm.password_reset_challenges (
                id, user_id, token_hash, created_at, expires_at, consumed_at, revoked_at
            )
            VALUES (
                pg_catalog.gen_random_uuid(),
                v_user_id,
                p_token_digest,
                v_now,
                v_now + interval '30 minutes',
                NULL,
                NULL
            );

            RETURN TRUE;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.complete_password_reset(
            p_token_digest BYTEA,
            p_new_password_hash TEXT
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_now TIMESTAMPTZ;
            v_user_id UUID;
            v_challenge_id UUID;
            v_u_status VARCHAR(20);
            v_u_verified TIMESTAMPTZ;
            v_c_expires TIMESTAMPTZ;
            v_c_consumed TIMESTAMPTZ;
            v_c_revoked TIMESTAMPTZ;
        BEGIN
            IF p_token_digest IS NULL OR pg_catalog.octet_length(p_token_digest) <> 32 THEN
                RAISE EXCEPTION 'AUTH_TOKEN_INVALID' USING ERRCODE = '22023';
            END IF;
            IF p_new_password_hash IS NULL OR pg_catalog.length(p_new_password_hash) = 0 THEN
                RAISE EXCEPTION 'VALIDATION_ERROR' USING ERRCODE = '22023';
            END IF;

            SELECT c.id, c.user_id
              INTO v_challenge_id, v_user_id
            FROM mmm.password_reset_challenges AS c
            WHERE c.token_hash = p_token_digest;

            IF v_challenge_id IS NULL THEN
                RAISE EXCEPTION 'AUTH_TOKEN_INVALID' USING ERRCODE = 'P0001';
            END IF;

            -- Lock order: users FOR UPDATE -> challenge FOR UPDATE -> sessions FOR UPDATE asc.
            SELECT u.account_status, u.email_verified_at
              INTO v_u_status, v_u_verified
            FROM mmm.users AS u
            WHERE u.id = v_user_id
            FOR UPDATE;

            SELECT c.expires_at, c.consumed_at, c.revoked_at
              INTO v_c_expires, v_c_consumed, v_c_revoked
            FROM mmm.password_reset_challenges AS c
            WHERE c.id = v_challenge_id
            FOR UPDATE;

            PERFORM 1
            FROM mmm.user_sessions AS s
            WHERE s.user_id = v_user_id
              AND s.revoked_at IS NULL
            ORDER BY s.id ASC
            FOR UPDATE;

            v_now := pg_catalog.clock_timestamp();

            -- Never verifies PENDING_EMAIL or reactivates SUSPENDED/LOCKED/DEACTIVATED.
            IF v_u_status <> 'ACTIVE'
               OR v_u_verified IS NULL
               OR v_c_consumed IS NOT NULL
               OR v_c_revoked IS NOT NULL
               OR v_c_expires <= v_now THEN
                RAISE EXCEPTION 'AUTH_TOKEN_INVALID' USING ERRCODE = 'P0001';
            END IF;

            UPDATE mmm.password_reset_challenges
               SET consumed_at = v_now
             WHERE id = v_challenge_id;

            UPDATE mmm.password_reset_challenges
               SET revoked_at = v_now
             WHERE user_id = v_user_id
               AND id <> v_challenge_id
               AND consumed_at IS NULL
               AND revoked_at IS NULL;

            UPDATE mmm.users
               SET password_hash = p_new_password_hash,
                   credential_version = credential_version + 1,
                   updated_at = v_now
             WHERE id = v_user_id;

            UPDATE mmm.user_sessions
               SET revoked_at = v_now
             WHERE user_id = v_user_id
               AND revoked_at IS NULL;

            RETURN TRUE;
        END;
        $$
        """
    )

    # Apply least-privilege EXECUTE ACLs BEFORE transferring ownership (INHERIT FALSE safe).
    auth_functions = [
        "mmm.register_pending_user_with_verification(VARCHAR, VARCHAR, VARCHAR, TEXT, BYTEA)",
        "mmm.lookup_login_credential(VARCHAR)",
        "mmm.issue_email_verification_challenge(VARCHAR, BYTEA)",
        "mmm.complete_email_verification(BYTEA)",
        "mmm.create_user_session(UUID, BYTEA, INTEGER)",
        "mmm.resolve_user_session(BYTEA)",
        "mmm.list_user_sessions(BYTEA)",
        "mmm.revoke_user_session(BYTEA)",
        "mmm.revoke_user_session(BYTEA, UUID)",
        "mmm.revoke_all_user_sessions(BYTEA)",
        "mmm.rotate_user_session(BYTEA, BYTEA, INTEGER)",
        "mmm.issue_password_reset_challenge(VARCHAR, BYTEA)",
        "mmm.complete_password_reset(BYTEA, TEXT)",
    ]
    for sig in auth_functions:
        op.execute(f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC, mmm_app, mmm_auth_app")
        op.execute(f"GRANT EXECUTE ON FUNCTION {sig} TO mmm_auth_app")
        op.execute(f"ALTER FUNCTION {sig} OWNER TO mmm_auth_executor")

    op.execute(
        """
        CREATE FUNCTION mmm.lock_eligible_user_for_operation(
            p_user_id UUID
        )
        RETURNS TABLE (
            account_status VARCHAR(20),
            email_verified_at TIMESTAMPTZ
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        BEGIN
            RETURN QUERY
            SELECT u.account_status, u.email_verified_at
            FROM mmm.users AS u
            WHERE u.id = p_user_id
            FOR SHARE;
        END;
        $$
        """
    )

    validator_sig = "mmm.validate_session_for_operation(BYTEA, BOOLEAN)"
    op.execute(f"REVOKE ALL ON FUNCTION {validator_sig} FROM PUBLIC, mmm_app, mmm_auth_app")
    op.execute(f"GRANT EXECUTE ON FUNCTION {validator_sig} TO mmm_operation_executor")
    op.execute(f"ALTER FUNCTION {validator_sig} OWNER TO mmm_auth_executor")

    lock_user_sig = "mmm.lock_eligible_user_for_operation(UUID)"
    op.execute(f"REVOKE ALL ON FUNCTION {lock_user_sig} FROM PUBLIC, mmm_app, mmm_auth_app")
    op.execute(f"GRANT EXECUTE ON FUNCTION {lock_user_sig} TO mmm_operation_executor")
    op.execute(f"ALTER FUNCTION {lock_user_sig} OWNER TO mmm_auth_executor")


def downgrade() -> None:
    for sig in [
        "mmm.complete_password_reset(BYTEA, TEXT)",
        "mmm.issue_password_reset_challenge(VARCHAR, BYTEA)",
        "mmm.rotate_user_session(BYTEA, BYTEA, INTEGER)",
        "mmm.revoke_all_user_sessions(BYTEA)",
        "mmm.revoke_user_session(BYTEA, UUID)",
        "mmm.revoke_user_session(BYTEA)",
        "mmm.list_user_sessions(BYTEA)",
        "mmm.resolve_user_session(BYTEA)",
        "mmm.lock_eligible_user_for_operation(UUID)",
        "mmm.validate_session_for_operation(BYTEA, BOOLEAN)",
        "mmm.create_user_session(UUID, BYTEA, INTEGER)",
        "mmm.complete_email_verification(BYTEA)",
        "mmm.issue_email_verification_challenge(VARCHAR, BYTEA)",
        "mmm.lookup_login_credential(VARCHAR)",
        "mmm.register_pending_user_with_verification(VARCHAR, VARCHAR, VARCHAR, TEXT, BYTEA)",
    ]:
        op.execute(f"DROP FUNCTION IF EXISTS {sig}")

    op.execute("DROP TABLE IF EXISTS mmm.password_reset_challenges")
    op.execute("DROP TABLE IF EXISTS mmm.email_verification_challenges")
    op.execute("DROP TABLE IF EXISTS mmm.user_sessions")
    op.execute("DROP TABLE IF EXISTS mmm.users")
