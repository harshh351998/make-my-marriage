"""Foundation workspaces, weddings, families, history, and operation contexts.

Revision ID: 0002_ws_wedding_family
Revises: 0001_identity_auth
Create Date: 2026-12-28

Implements Physical-Database-Design-v1.0.md sections 4.2-4.4, 5.1-5.2, 6-8
and Database-Bootstrap-and-Migration-Specification-v1.0.md section 7.
Preserves approved DFR-15 Option C (ENDED) and DFR-16 (SUSPENDED).
Direct family-membership termination remains deferred (no end_family_membership).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_ws_wedding_family"
down_revision: str | None = "0001_identity_auth"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Tables (11 tables; 4 in 0001 + 11 in 0002 = 15 physical tables)
    # ------------------------------------------------------------------

    # 1a. mmm.workspaces (circular owner FK added after workspace_memberships)
    op.execute(
        """
        CREATE TABLE mmm.workspaces (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            display_name VARCHAR(150) NOT NULL,
            lifecycle_status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
            current_owner_membership_id UUID NULL,
            created_by_user_id UUID NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT pk_workspaces PRIMARY KEY (id),
            CONSTRAINT fk_workspaces_created_by_user_id_users
                FOREIGN KEY (created_by_user_id) REFERENCES mmm.users (id) ON DELETE RESTRICT,
            CONSTRAINT ck_workspaces_display_name_not_blank CHECK (btrim(display_name) <> ''),
            CONSTRAINT ck_workspaces_lifecycle_status_valid
                CHECK (lifecycle_status IN ('ACTIVE','INACTIVE'))
        )
        """
    )

    # 1b. mmm.workspace_memberships (CFM-09)
    op.execute(
        """
        CREATE TABLE mmm.workspace_memberships (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            workspace_id UUID NOT NULL,
            user_id UUID NOT NULL,
            status VARCHAR(20) NOT NULL,
            joined_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            suspended_at TIMESTAMPTZ NULL,
            ended_at TIMESTAMPTZ NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT pk_workspace_memberships PRIMARY KEY (id),
            CONSTRAINT fk_workspace_memberships_workspace_id_workspaces
                FOREIGN KEY (workspace_id) REFERENCES mmm.workspaces (id) ON DELETE RESTRICT,
            CONSTRAINT fk_workspace_memberships_user_id_users
                FOREIGN KEY (user_id) REFERENCES mmm.users (id) ON DELETE RESTRICT,
            CONSTRAINT ck_workspace_memberships_status_valid
                CHECK (status IN ('ACTIVE','SUSPENDED','ENDED')),
            CONSTRAINT ck_workspace_memberships_state_timestamps CHECK (
                (status = 'ACTIVE' AND suspended_at IS NULL AND ended_at IS NULL) OR
                (status = 'SUSPENDED' AND suspended_at IS NOT NULL AND ended_at IS NULL) OR
                (status = 'ENDED' AND suspended_at IS NULL AND ended_at IS NOT NULL)
            ),
            CONSTRAINT uq_ws_memberships_ws_id UNIQUE (workspace_id, id),
            CONSTRAINT uq_ws_memberships_ws_id_user UNIQUE (workspace_id, id, user_id)
        )
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_ws_memberships_open_period
            ON mmm.workspace_memberships (workspace_id, user_id)
            WHERE status IN ('ACTIVE','SUSPENDED')
        """
    )

    # Deferred composite FK resolving workspaces <-> workspace_memberships cycle (CFM-06).
    op.execute(
        """
        ALTER TABLE mmm.workspaces
            ADD CONSTRAINT fk_workspaces_current_owner
            FOREIGN KEY (id, current_owner_membership_id)
            REFERENCES mmm.workspace_memberships (workspace_id, id)
            ON DELETE RESTRICT
            DEFERRABLE INITIALLY DEFERRED
        """
    )

    # 1c. mmm.workspace_ownership_history (protected append-only)
    op.execute(
        """
        CREATE TABLE mmm.workspace_ownership_history (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            workspace_id UUID NOT NULL,
            event_type VARCHAR(30) NOT NULL,
            previous_membership_id UUID NULL,
            previous_owner_user_id UUID NULL,
            new_membership_id UUID NOT NULL,
            new_owner_user_id UUID NOT NULL,
            actor_user_id UUID NOT NULL,
            reason TEXT NULL,
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT pk_workspace_ownership_history PRIMARY KEY (id),
            CONSTRAINT fk_workspace_ownership_history_workspace_id_workspaces
                FOREIGN KEY (workspace_id) REFERENCES mmm.workspaces (id) ON DELETE RESTRICT,
            CONSTRAINT fk_workspace_ownership_history_actor_user_id_users
                FOREIGN KEY (actor_user_id) REFERENCES mmm.users (id) ON DELETE RESTRICT,
            CONSTRAINT fk_ws_owner_hist_prev_member
                FOREIGN KEY (workspace_id, previous_membership_id, previous_owner_user_id)
                REFERENCES mmm.workspace_memberships (workspace_id, id, user_id)
                ON DELETE RESTRICT,
            CONSTRAINT fk_ws_owner_hist_new_member
                FOREIGN KEY (workspace_id, new_membership_id, new_owner_user_id)
                REFERENCES mmm.workspace_memberships (workspace_id, id, user_id)
                ON DELETE RESTRICT,
            CONSTRAINT ck_workspace_ownership_history_event_type_valid
                CHECK (event_type IN ('INITIAL_ASSIGNMENT','TRANSFER')),
            CONSTRAINT ck_workspace_ownership_history_previous_tuple_consistent CHECK (
                (event_type = 'INITIAL_ASSIGNMENT'
                    AND previous_membership_id IS NULL
                    AND previous_owner_user_id IS NULL) OR
                (event_type = 'TRANSFER'
                    AND previous_membership_id IS NOT NULL
                    AND previous_owner_user_id IS NOT NULL)
            )
        )
        """
    )

    # 1d. mmm.workspace_membership_events (protected append-only)
    op.execute(
        """
        CREATE TABLE mmm.workspace_membership_events (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            workspace_id UUID NOT NULL,
            membership_id UUID NOT NULL,
            user_id UUID NOT NULL,
            event_type VARCHAR(30) NOT NULL,
            actor_user_id UUID NOT NULL,
            reason TEXT NULL,
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT pk_workspace_membership_events PRIMARY KEY (id),
            CONSTRAINT fk_ws_member_events_member
                FOREIGN KEY (workspace_id, membership_id, user_id)
                REFERENCES mmm.workspace_memberships (workspace_id, id, user_id)
                ON DELETE RESTRICT,
            CONSTRAINT fk_workspace_membership_events_actor_user_id_users
                FOREIGN KEY (actor_user_id) REFERENCES mmm.users (id) ON DELETE RESTRICT,
            CONSTRAINT ck_workspace_membership_events_event_type_valid
                CHECK (event_type IN ('CREATED','SUSPENDED','RESTORED','ENDED'))
        )
        """
    )

    # 1e. mmm.weddings
    op.execute(
        """
        CREATE TABLE mmm.weddings (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            workspace_id UUID NOT NULL,
            display_name VARCHAR(200) NOT NULL,
            bride_display_name VARCHAR(150) NULL,
            groom_display_name VARCHAR(150) NULL,
            wedding_date DATE NULL,
            timezone VARCHAR(64) NOT NULL,
            lifecycle_status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
            created_by_user_id UUID NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT pk_weddings PRIMARY KEY (id),
            CONSTRAINT fk_weddings_workspace_id_workspaces
                FOREIGN KEY (workspace_id) REFERENCES mmm.workspaces (id) ON DELETE RESTRICT,
            CONSTRAINT fk_weddings_created_by_user_id_users
                FOREIGN KEY (created_by_user_id) REFERENCES mmm.users (id) ON DELETE RESTRICT,
            CONSTRAINT ck_weddings_display_name_not_blank CHECK (btrim(display_name) <> ''),
            CONSTRAINT ck_weddings_timezone_not_blank CHECK (btrim(timezone) <> ''),
            CONSTRAINT ck_weddings_lifecycle_status_valid CHECK (
                lifecycle_status IN (
                    'DRAFT','PLANNING','ACTIVE','COMPLETED','CANCELLED','ARCHIVED'
                )
            ),
            CONSTRAINT uq_weddings_workspace_id UNIQUE (workspace_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_weddings_ws_status
            ON mmm.weddings (workspace_id, lifecycle_status)
        """
    )

    # 1f. mmm.wedding_settings
    op.execute(
        """
        CREATE TABLE mmm.wedding_settings (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            wedding_id UUID NOT NULL,
            default_language VARCHAR(20) NOT NULL DEFAULT 'en',
            timezone VARCHAR(64) NOT NULL,
            guest_access_enabled BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT pk_wedding_settings PRIMARY KEY (id),
            CONSTRAINT fk_wedding_settings_wedding_id_weddings
                FOREIGN KEY (wedding_id) REFERENCES mmm.weddings (id) ON DELETE RESTRICT,
            CONSTRAINT uq_wedding_settings_wedding_id UNIQUE (wedding_id)
        )
        """
    )

    # 1g. mmm.families (CFM-10)
    op.execute(
        """
        CREATE TABLE mmm.families (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            wedding_id UUID NOT NULL,
            family_type VARCHAR(20) NOT NULL,
            display_name VARCHAR(150) NOT NULL,
            lifecycle_status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
            created_by_user_id UUID NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT pk_families PRIMARY KEY (id),
            CONSTRAINT fk_families_wedding_id_weddings
                FOREIGN KEY (wedding_id) REFERENCES mmm.weddings (id) ON DELETE RESTRICT,
            CONSTRAINT fk_families_created_by_user_id_users
                FOREIGN KEY (created_by_user_id) REFERENCES mmm.users (id) ON DELETE RESTRICT,
            CONSTRAINT ck_families_family_type_valid
                CHECK (family_type IN ('BRIDE','GROOM')),
            CONSTRAINT ck_families_display_name_not_blank CHECK (btrim(display_name) <> ''),
            CONSTRAINT ck_families_lifecycle_status_valid
                CHECK (lifecycle_status IN ('ACTIVE','INACTIVE')),
            CONSTRAINT uq_families_wedding_id UNIQUE (wedding_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_families_active_type
            ON mmm.families (wedding_id, family_type)
            WHERE lifecycle_status = 'ACTIVE'
        """
    )

    # 1h. mmm.family_memberships (CFM-11 + DFR-15 Option C + DFR-16)
    op.execute(
        """
        CREATE TABLE mmm.family_memberships (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            workspace_id UUID NOT NULL,
            workspace_membership_id UUID NOT NULL,
            user_id UUID NOT NULL,
            wedding_id UUID NOT NULL,
            family_id UUID NOT NULL,
            status VARCHAR(20) NOT NULL,
            joined_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            ended_at TIMESTAMPTZ NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT pk_family_memberships PRIMARY KEY (id),
            CONSTRAINT fk_family_memberships_ws_member
                FOREIGN KEY (workspace_id, workspace_membership_id, user_id)
                REFERENCES mmm.workspace_memberships (workspace_id, id, user_id)
                ON DELETE RESTRICT,
            CONSTRAINT fk_family_memberships_wedding
                FOREIGN KEY (workspace_id, wedding_id)
                REFERENCES mmm.weddings (workspace_id, id)
                ON DELETE RESTRICT,
            CONSTRAINT fk_family_memberships_family
                FOREIGN KEY (wedding_id, family_id)
                REFERENCES mmm.families (wedding_id, id)
                ON DELETE RESTRICT,
            CONSTRAINT ck_family_memberships_status_valid
                CHECK (status IN ('ACTIVE','ENDED')),
            CONSTRAINT ck_family_memberships_state_timestamps CHECK (
                (status = 'ACTIVE' AND ended_at IS NULL) OR
                (status = 'ENDED' AND ended_at IS NOT NULL)
            )
        )
        """
    )
    # Approved DFR-15 Option C index: permits rejoin under a new workspace_membership_id.
    op.execute(
        """
        CREATE UNIQUE INDEX uq_family_memberships_active_period
            ON mmm.family_memberships (family_id, workspace_membership_id)
            WHERE status = 'ACTIVE'
        """
    )

    # 1i. mmm.family_membership_events (protected append-only; no WORKSPACE_MEMBERSHIP_ENDED)
    op.execute(
        """
        CREATE TABLE mmm.family_membership_events (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            workspace_id UUID NOT NULL,
            family_membership_id UUID NOT NULL,
            user_id UUID NOT NULL,
            event_type VARCHAR(20) NOT NULL,
            cause VARCHAR(40) NOT NULL,
            actor_user_id UUID NOT NULL,
            reason TEXT NULL,
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT pk_family_membership_events PRIMARY KEY (id),
            CONSTRAINT fk_family_member_events_fm
                FOREIGN KEY (family_membership_id)
                REFERENCES mmm.family_memberships (id) ON DELETE RESTRICT,
            CONSTRAINT fk_family_membership_events_actor_user_id_users
                FOREIGN KEY (actor_user_id) REFERENCES mmm.users (id) ON DELETE RESTRICT,
            CONSTRAINT ck_family_membership_events_event_type_valid
                CHECK (event_type IN ('CREATED','ENDED')),
            CONSTRAINT ck_family_membership_events_cause_valid
                CHECK (cause IN ('DIRECT_ADD','DIRECT_END'))
        )
        """
    )

    # 1j. mmm.family_lifecycle_history (protected append-only)
    op.execute(
        """
        CREATE TABLE mmm.family_lifecycle_history (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            wedding_id UUID NOT NULL,
            family_id UUID NOT NULL,
            event_type VARCHAR(30) NOT NULL,
            actor_user_id UUID NOT NULL,
            reason TEXT NULL,
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT pk_family_lifecycle_history PRIMARY KEY (id),
            CONSTRAINT fk_family_lifecycle_hist_family
                FOREIGN KEY (wedding_id, family_id)
                REFERENCES mmm.families (wedding_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_family_lifecycle_history_actor_user_id_users
                FOREIGN KEY (actor_user_id) REFERENCES mmm.users (id) ON DELETE RESTRICT,
            CONSTRAINT ck_family_lifecycle_history_event_type_valid
                CHECK (event_type IN ('CREATED','DEACTIVATED','REACTIVATED'))
        )
        """
    )

    # 1k. mmm.operation_contexts (ephemeral tx-local; workspace_id UUID NOT NULL, NO FK)
    op.execute(
        """
        CREATE TABLE mmm.operation_contexts (
            context_id UUID NOT NULL DEFAULT gen_random_uuid(),
            transaction_id XID8 NOT NULL DEFAULT pg_current_xact_id(),
            backend_pid INTEGER NOT NULL DEFAULT pg_backend_pid(),
            actor_user_id UUID NOT NULL,
            operation_code VARCHAR(80) NOT NULL,
            workspace_id UUID NOT NULL,
            target_type VARCHAR(40) NOT NULL,
            target_id UUID NOT NULL,
            request_fingerprint BYTEA NULL,
            opened_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT pk_operation_contexts PRIMARY KEY (context_id),
            CONSTRAINT fk_operation_contexts_actor_user_id_users
                FOREIGN KEY (actor_user_id) REFERENCES mmm.users (id) ON DELETE RESTRICT,
            CONSTRAINT ck_operation_contexts_request_fingerprint_len_32 CHECK (
                request_fingerprint IS NULL OR octet_length(request_fingerprint) = 32
            ),
            CONSTRAINT uq_op_ctx_tx_pid UNIQUE (transaction_id, backend_pid)
        )
        """
    )

    # ------------------------------------------------------------------
    # 2. Explicit table/column privileges (section 5.1)
    # ------------------------------------------------------------------
    op.execute(
        """
        REVOKE ALL ON TABLE
            mmm.workspaces,
            mmm.workspace_memberships,
            mmm.workspace_ownership_history,
            mmm.workspace_membership_events,
            mmm.weddings,
            mmm.wedding_settings,
            mmm.families,
            mmm.family_memberships,
            mmm.family_membership_events,
            mmm.family_lifecycle_history,
            mmm.operation_contexts
        FROM PUBLIC, mmm_app, mmm_auth_app, mmm_auth_executor
        """
    )

    # mmm_operation_executor column-level privileges (no DELETE on business/history tables).
    op.execute(
        """
        GRANT SELECT (id, lifecycle_status, current_owner_membership_id)
            ON TABLE mmm.workspaces TO mmm_operation_executor;
        GRANT INSERT (
            id, display_name, lifecycle_status, current_owner_membership_id,
            created_by_user_id, created_at, updated_at
        ) ON TABLE mmm.workspaces TO mmm_operation_executor;
        GRANT UPDATE (current_owner_membership_id, display_name, updated_at)
            ON TABLE mmm.workspaces TO mmm_operation_executor;

        GRANT SELECT (id, workspace_id, user_id, status)
            ON TABLE mmm.workspace_memberships TO mmm_operation_executor;
        GRANT INSERT (
            id, workspace_id, user_id, status, joined_at, suspended_at, ended_at, created_at
        ) ON TABLE mmm.workspace_memberships TO mmm_operation_executor;
        GRANT UPDATE (status, suspended_at, ended_at)
            ON TABLE mmm.workspace_memberships TO mmm_operation_executor;

        GRANT SELECT (id, workspace_id, lifecycle_status)
            ON TABLE mmm.weddings TO mmm_operation_executor;
        GRANT INSERT (
            id, workspace_id, display_name, bride_display_name, groom_display_name,
            wedding_date, timezone, lifecycle_status, created_by_user_id, created_at, updated_at
        ) ON TABLE mmm.weddings TO mmm_operation_executor;
        GRANT UPDATE (
            display_name, bride_display_name, groom_display_name,
            wedding_date, timezone, updated_at
        ) ON TABLE mmm.weddings TO mmm_operation_executor;

        GRANT SELECT, INSERT, UPDATE
            ON TABLE mmm.wedding_settings TO mmm_operation_executor;

        GRANT SELECT (id, wedding_id, family_type, lifecycle_status)
            ON TABLE mmm.families TO mmm_operation_executor;
        GRANT INSERT (
            id, wedding_id, family_type, display_name, lifecycle_status,
            created_by_user_id, created_at, updated_at
        ) ON TABLE mmm.families TO mmm_operation_executor;

        GRANT SELECT (
            id, workspace_id, workspace_membership_id, user_id, wedding_id, family_id, status
        ) ON TABLE mmm.family_memberships TO mmm_operation_executor;
        GRANT INSERT (
            id, workspace_id, workspace_membership_id, user_id, wedding_id,
            family_id, status, joined_at, ended_at, created_at
        ) ON TABLE mmm.family_memberships TO mmm_operation_executor;
        GRANT UPDATE (status, ended_at)
            ON TABLE mmm.family_memberships TO mmm_operation_executor;

        -- Table-level DELETE (not invalid column-level DELETE) on operation_contexts.
        GRANT SELECT, INSERT, DELETE
            ON TABLE mmm.operation_contexts TO mmm_operation_executor;
        """
    )

    # mmm_history_writer: minimal SELECT on validation columns + INSERT only on 4 history tables.
    op.execute(
        """
        GRANT SELECT (id, lifecycle_status, current_owner_membership_id)
            ON TABLE mmm.workspaces TO mmm_history_writer;
        GRANT SELECT (id, workspace_id, user_id, status)
            ON TABLE mmm.workspace_memberships TO mmm_history_writer;
        GRANT SELECT (id, workspace_id, lifecycle_status)
            ON TABLE mmm.weddings TO mmm_history_writer;
        GRANT SELECT (id, wedding_id, family_type, lifecycle_status)
            ON TABLE mmm.families TO mmm_history_writer;
        GRANT SELECT (
            id, workspace_id, workspace_membership_id, user_id, wedding_id, family_id, status
        ) ON TABLE mmm.family_memberships TO mmm_history_writer;

        GRANT INSERT ON TABLE
            mmm.workspace_ownership_history,
            mmm.workspace_membership_events,
            mmm.family_membership_events,
            mmm.family_lifecycle_history
        TO mmm_history_writer;
        """
    )

    # ------------------------------------------------------------------
    # 3. Operation-context helpers (owner: mmm_operation_executor)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE FUNCTION mmm.open_operation_context(
            p_actor_user_id UUID,
            p_operation_code VARCHAR(80),
            p_workspace_id UUID,
            p_target_type VARCHAR(40),
            p_target_id UUID,
            p_request_fingerprint BYTEA DEFAULT NULL
        )
        RETURNS UUID
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_ctx_id UUID := pg_catalog.gen_random_uuid();
        BEGIN
            IF p_request_fingerprint IS NOT NULL
               AND pg_catalog.octet_length(p_request_fingerprint) <> 32 THEN
                RAISE EXCEPTION 'VALIDATION_ERROR' USING ERRCODE = '22023';
            END IF;

            INSERT INTO mmm.operation_contexts (
                context_id, transaction_id, backend_pid, actor_user_id,
                operation_code, workspace_id, target_type, target_id,
                request_fingerprint, opened_at
            )
            VALUES (
                v_ctx_id,
                pg_catalog.pg_current_xact_id(),
                pg_catalog.pg_backend_pid(),
                p_actor_user_id,
                p_operation_code,
                p_workspace_id,
                p_target_type,
                p_target_id,
                p_request_fingerprint,
                pg_catalog.clock_timestamp()
            );

            RETURN v_ctx_id;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.close_operation_context(
            p_context_id UUID
        )
        RETURNS VOID
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_deleted INTEGER;
        BEGIN
            DELETE FROM mmm.operation_contexts
             WHERE context_id = p_context_id
               AND transaction_id = pg_catalog.pg_current_xact_id()
               AND backend_pid = pg_catalog.pg_backend_pid();

            GET DIAGNOSTICS v_deleted = ROW_COUNT;
            IF v_deleted <> 1 THEN
                RAISE EXCEPTION 'OPERATION_CONTEXT_INVALID' USING ERRCODE = 'P0001';
            END IF;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.read_current_operation_context()
        RETURNS TABLE (
            context_id UUID,
            actor_user_id UUID,
            operation_code VARCHAR(80),
            workspace_id UUID,
            target_type VARCHAR(40),
            target_id UUID,
            request_fingerprint BYTEA
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_count INTEGER;
        BEGIN
            SELECT pg_catalog.count(*)::INTEGER
              INTO v_count
            FROM mmm.operation_contexts AS c
            WHERE c.transaction_id = pg_catalog.pg_current_xact_id()
              AND c.backend_pid = pg_catalog.pg_backend_pid();

            IF v_count <> 1 THEN
                RAISE EXCEPTION 'OPERATION_CONTEXT_REQUIRED' USING ERRCODE = 'P0001';
            END IF;

            RETURN QUERY
            SELECT
                c.context_id,
                c.actor_user_id,
                c.operation_code,
                c.workspace_id,
                c.target_type,
                c.target_id,
                c.request_fingerprint
            FROM mmm.operation_contexts AS c
            WHERE c.transaction_id = pg_catalog.pg_current_xact_id()
              AND c.backend_pid = pg_catalog.pg_backend_pid();
        END;
        $$
        """
    )

    # Deferred leak guard owned by mmm_operation_executor (holds SELECT on operation_contexts).
    op.execute(
        """
        CREATE FUNCTION mmm.enforce_operation_context_closed()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM mmm.operation_contexts AS c
                WHERE c.transaction_id = pg_catalog.pg_current_xact_id()
                  AND c.backend_pid = pg_catalog.pg_backend_pid()
            ) THEN
                RAISE EXCEPTION 'OPERATION_CONTEXT_LEAKED' USING ERRCODE = 'P0001';
            END IF;
            RETURN NULL;
        END;
        $$
        """
    )

    # Internal effective-access predicate helper (DFR-15 Option C + DFR-16).
    op.execute(
        """
        CREATE FUNCTION mmm.has_effective_family_access(
            p_user_id UUID,
            p_wedding_id UUID,
            p_family_id UUID
        )
        RETURNS BOOLEAN
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_fm_id UUID;
            v_ws_id UUID;
            v_wm_id UUID;
            v_wm_status VARCHAR(20);
            v_fm_status VARCHAR(20);
            v_f_status VARCHAR(20);
            v_w_status VARCHAR(20);
            v_ws_status VARCHAR(20);
        BEGIN
            -- Find candidate active family_membership row, then lock wm FOR SHARE and re-read.
            FOR v_fm_id, v_ws_id, v_wm_id IN
                SELECT fm.id, fm.workspace_id, fm.workspace_membership_id
                FROM mmm.family_memberships AS fm
                WHERE fm.user_id = p_user_id
                  AND fm.wedding_id = p_wedding_id
                  AND fm.family_id = p_family_id
                  AND fm.status = 'ACTIVE'
                ORDER BY fm.workspace_membership_id ASC
            LOOP
                SELECT ws.lifecycle_status
                  INTO v_ws_status
                FROM mmm.workspaces AS ws
                WHERE ws.id = v_ws_id
                FOR SHARE;

                SELECT w.lifecycle_status
                  INTO v_w_status
                FROM mmm.weddings AS w
                WHERE w.id = p_wedding_id
                  AND w.workspace_id = v_ws_id
                FOR SHARE;

                SELECT wm.status
                  INTO v_wm_status
                FROM mmm.workspace_memberships AS wm
                WHERE wm.id = v_wm_id
                  AND wm.workspace_id = v_ws_id
                  AND wm.user_id = p_user_id
                FOR SHARE;

                -- DFR-03 deferred: mmm_operation_executor has no UPDATE on mmm.families,
                -- so PG disallows FOR SHARE here; read lifecycle_status directly.
                SELECT f.lifecycle_status
                  INTO v_f_status
                FROM mmm.families AS f
                WHERE f.id = p_family_id
                  AND f.wedding_id = p_wedding_id;

                SELECT fm.status
                  INTO v_fm_status
                FROM mmm.family_memberships AS fm
                WHERE fm.id = v_fm_id
                FOR SHARE;

                IF v_fm_status = 'ACTIVE'
                   AND v_wm_status = 'ACTIVE'
                   AND v_f_status = 'ACTIVE'
                   AND v_w_status = 'ACTIVE'
                   AND v_ws_status = 'ACTIVE' THEN
                    RETURN TRUE;
                END IF;
            END LOOP;

            RETURN FALSE;
        END;
        $$
        """
    )

    # ------------------------------------------------------------------
    # 4. Invariant & history trigger functions (owner: mmm_history_writer)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE FUNCTION mmm.enforce_workspace_owner_invariant()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_ws_id UUID;
            v_ws_status VARCHAR(20);
            v_owner_mid UUID;
            v_member_status VARCHAR(20);
        BEGIN
            IF TG_TABLE_NAME = 'workspaces' THEN
                v_ws_id := NEW.id;
            ELSE
                v_ws_id := NEW.workspace_id;
            END IF;

            SELECT ws.lifecycle_status, ws.current_owner_membership_id
              INTO v_ws_status, v_owner_mid
            FROM mmm.workspaces AS ws
            WHERE ws.id = v_ws_id;

            IF v_ws_status = 'ACTIVE' THEN
                IF v_owner_mid IS NULL THEN
                    RAISE EXCEPTION 'ACTIVE_WORKSPACE_REQUIRES_OWNER' USING ERRCODE = '23514';
                END IF;

                SELECT wm.status
                  INTO v_member_status
                FROM mmm.workspace_memberships AS wm
                WHERE wm.workspace_id = v_ws_id
                  AND wm.id = v_owner_mid;

                IF v_member_status IS DISTINCT FROM 'ACTIVE' THEN
                    RAISE EXCEPTION 'ACTIVE_WORKSPACE_REQUIRES_ACTIVE_OWNER'
                        USING ERRCODE = '23514';
                END IF;
            END IF;

            RETURN NULL;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.guard_workspace_membership_update()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_ws_status VARCHAR(20);
            v_owner_mid UUID;
        BEGIN
            IF NEW.id <> OLD.id
               OR NEW.workspace_id <> OLD.workspace_id
               OR NEW.user_id <> OLD.user_id
               OR NEW.joined_at <> OLD.joined_at THEN
                RAISE EXCEPTION 'MEMBERSHIP_IDENTITY_IMMUTABLE' USING ERRCODE = '23514';
            END IF;

            IF OLD.status = 'ENDED' AND NEW.status <> 'ENDED' THEN
                RAISE EXCEPTION 'MEMBERSHIP_PERIOD_ENDED' USING ERRCODE = '23514';
            END IF;

            IF OLD.status = 'ACTIVE' AND NEW.status IN ('SUSPENDED','ENDED') THEN
                SELECT ws.lifecycle_status, ws.current_owner_membership_id
                  INTO v_ws_status, v_owner_mid
                FROM mmm.workspaces AS ws
                WHERE ws.id = OLD.workspace_id;

                IF v_ws_status = 'ACTIVE' AND v_owner_mid = OLD.id THEN
                    RAISE EXCEPTION 'OWNER_MEMBERSHIP_CANNOT_BE_SUSPENDED_OR_ENDED'
                        USING ERRCODE = '23514';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.enforce_wedding_families_invariant()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_wedding_id UUID;
            v_w_status VARCHAR(20);
            v_bride_count INTEGER;
            v_groom_count INTEGER;
        BEGIN
            IF TG_TABLE_NAME = 'weddings' THEN
                v_wedding_id := NEW.id;
            ELSIF TG_OP = 'DELETE' THEN
                v_wedding_id := OLD.wedding_id;
            ELSE
                v_wedding_id := NEW.wedding_id;
            END IF;

            SELECT w.lifecycle_status
              INTO v_w_status
            FROM mmm.weddings AS w
            WHERE w.id = v_wedding_id;

            IF v_w_status = 'ACTIVE' THEN
                SELECT
                    pg_catalog.count(*) FILTER (
                        WHERE f.family_type = 'BRIDE' AND f.lifecycle_status = 'ACTIVE'
                    )::INTEGER,
                    pg_catalog.count(*) FILTER (
                        WHERE f.family_type = 'GROOM' AND f.lifecycle_status = 'ACTIVE'
                    )::INTEGER
                  INTO v_bride_count, v_groom_count
                FROM mmm.families AS f
                WHERE f.wedding_id = v_wedding_id;

                IF v_bride_count <> 1 OR v_groom_count <> 1 THEN
                    RAISE EXCEPTION 'ACTIVE_WEDDING_REQUIRES_BRIDE_AND_GROOM_FAMILIES'
                        USING ERRCODE = '23514';
                END IF;
            END IF;

            RETURN NULL;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.guard_family_immutability()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        BEGIN
            IF NEW.id <> OLD.id
               OR NEW.wedding_id <> OLD.wedding_id
               OR NEW.family_type <> OLD.family_type THEN
                RAISE EXCEPTION 'FAMILY_IDENTITY_IMMUTABLE' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.guard_family_membership_update()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        BEGIN
            IF NEW.id <> OLD.id
               OR NEW.workspace_id <> OLD.workspace_id
               OR NEW.workspace_membership_id <> OLD.workspace_membership_id
               OR NEW.user_id <> OLD.user_id
               OR NEW.wedding_id <> OLD.wedding_id
               OR NEW.family_id <> OLD.family_id
               OR NEW.joined_at <> OLD.joined_at THEN
                RAISE EXCEPTION 'FAMILY_MEMBERSHIP_IDENTITY_IMMUTABLE' USING ERRCODE = '23514';
            END IF;

            IF OLD.status = 'ENDED' AND NEW.status <> 'ENDED' THEN
                RAISE EXCEPTION 'FAMILY_MEMBERSHIP_PERIOD_ENDED' USING ERRCODE = '23514';
            END IF;

            RETURN NEW;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.record_workspace_ownership_history()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_ctx RECORD;
            v_prev_uid UUID;
            v_new_uid UUID;
            v_event_type VARCHAR(30);
        BEGIN
            IF NEW.current_owner_membership_id IS NULL
               OR NEW.current_owner_membership_id IS NOT DISTINCT FROM
                  OLD.current_owner_membership_id THEN
                RETURN NEW;
            END IF;

            SELECT * INTO v_ctx FROM mmm.read_current_operation_context();
            IF v_ctx.workspace_id <> NEW.id THEN
                RAISE EXCEPTION 'OPERATION_CONTEXT_MISMATCH' USING ERRCODE = 'P0001';
            END IF;

            SELECT wm.user_id INTO v_new_uid
            FROM mmm.workspace_memberships AS wm
            WHERE wm.workspace_id = NEW.id
              AND wm.id = NEW.current_owner_membership_id;

            IF OLD.current_owner_membership_id IS NULL THEN
                v_event_type := 'INITIAL_ASSIGNMENT';
                v_prev_uid := NULL;
            ELSE
                v_event_type := 'TRANSFER';
                SELECT wm.user_id INTO v_prev_uid
                FROM mmm.workspace_memberships AS wm
                WHERE wm.workspace_id = NEW.id
                  AND wm.id = OLD.current_owner_membership_id;
            END IF;

            INSERT INTO mmm.workspace_ownership_history (
                id, workspace_id, event_type,
                previous_membership_id, previous_owner_user_id,
                new_membership_id, new_owner_user_id,
                actor_user_id, reason, occurred_at
            )
            VALUES (
                pg_catalog.gen_random_uuid(),
                NEW.id,
                v_event_type,
                OLD.current_owner_membership_id,
                v_prev_uid,
                NEW.current_owner_membership_id,
                v_new_uid,
                v_ctx.actor_user_id,
                NULL,
                pg_catalog.clock_timestamp()
            );

            RETURN NEW;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.record_workspace_membership_event()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_ctx RECORD;
            v_event_type VARCHAR(30);
        BEGIN
            IF TG_OP = 'INSERT' THEN
                v_event_type := 'CREATED';
            ELSIF NEW.status IS NOT DISTINCT FROM OLD.status THEN
                RETURN NEW;
            ELSIF NEW.status = 'SUSPENDED' THEN
                v_event_type := 'SUSPENDED';
            ELSIF OLD.status = 'SUSPENDED' AND NEW.status = 'ACTIVE' THEN
                v_event_type := 'RESTORED';
            ELSIF NEW.status = 'ENDED' THEN
                v_event_type := 'ENDED';
            ELSE
                RAISE EXCEPTION 'INVALID_MEMBERSHIP_TRANSITION' USING ERRCODE = '23514';
            END IF;

            SELECT * INTO v_ctx FROM mmm.read_current_operation_context();
            IF v_ctx.workspace_id <> NEW.workspace_id THEN
                RAISE EXCEPTION 'OPERATION_CONTEXT_MISMATCH' USING ERRCODE = 'P0001';
            END IF;

            INSERT INTO mmm.workspace_membership_events (
                id, workspace_id, membership_id, user_id,
                event_type, actor_user_id, reason, occurred_at
            )
            VALUES (
                pg_catalog.gen_random_uuid(),
                NEW.workspace_id,
                NEW.id,
                NEW.user_id,
                v_event_type,
                v_ctx.actor_user_id,
                NULL,
                pg_catalog.clock_timestamp()
            );

            RETURN NEW;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.record_family_membership_event()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_ctx RECORD;
            v_event_type VARCHAR(20);
            v_cause VARCHAR(40);
        BEGIN
            IF TG_OP = 'INSERT' THEN
                v_event_type := 'CREATED';
                v_cause := 'DIRECT_ADD';
            ELSIF OLD.status = 'ACTIVE' AND NEW.status = 'ENDED' THEN
                v_event_type := 'ENDED';
                v_cause := 'DIRECT_END';
            ELSE
                RETURN NEW;
            END IF;

            SELECT * INTO v_ctx FROM mmm.read_current_operation_context();
            IF v_ctx.workspace_id <> NEW.workspace_id THEN
                RAISE EXCEPTION 'OPERATION_CONTEXT_MISMATCH' USING ERRCODE = 'P0001';
            END IF;

            INSERT INTO mmm.family_membership_events (
                id, workspace_id, family_membership_id, user_id,
                event_type, cause, actor_user_id, reason, occurred_at
            )
            VALUES (
                pg_catalog.gen_random_uuid(),
                NEW.workspace_id,
                NEW.id,
                NEW.user_id,
                v_event_type,
                v_cause,
                v_ctx.actor_user_id,
                NULL,
                pg_catalog.clock_timestamp()
            );

            RETURN NEW;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.record_family_lifecycle_history()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_ctx RECORD;
            v_ws_id UUID;
            v_event_type VARCHAR(30);
        BEGIN
            IF TG_OP = 'INSERT' THEN
                v_event_type := 'CREATED';
            ELSIF NEW.lifecycle_status IS NOT DISTINCT FROM OLD.lifecycle_status THEN
                RETURN NEW;
            ELSIF NEW.lifecycle_status = 'INACTIVE' THEN
                v_event_type := 'DEACTIVATED';
            ELSE
                v_event_type := 'REACTIVATED';
            END IF;

            SELECT w.workspace_id INTO v_ws_id
            FROM mmm.weddings AS w
            WHERE w.id = NEW.wedding_id;

            SELECT * INTO v_ctx FROM mmm.read_current_operation_context();
            IF v_ctx.workspace_id <> v_ws_id THEN
                RAISE EXCEPTION 'OPERATION_CONTEXT_MISMATCH' USING ERRCODE = 'P0001';
            END IF;

            INSERT INTO mmm.family_lifecycle_history (
                id, wedding_id, family_id, event_type,
                actor_user_id, reason, occurred_at
            )
            VALUES (
                pg_catalog.gen_random_uuid(),
                NEW.wedding_id,
                NEW.id,
                v_event_type,
                v_ctx.actor_user_id,
                NULL,
                pg_catalog.clock_timestamp()
            );

            RETURN NEW;
        END;
        $$
        """
    )

    # Bind triggers while mmm_schema_owner holds EXECUTE, then transfer ownership.
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER trg_check_workspace_owner_ws
            AFTER INSERT OR UPDATE OF lifecycle_status, current_owner_membership_id
            ON mmm.workspaces
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION mmm.enforce_workspace_owner_invariant();

        CREATE CONSTRAINT TRIGGER trg_check_workspace_owner_wm
            AFTER INSERT OR UPDATE OF status, workspace_id
            ON mmm.workspace_memberships
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION mmm.enforce_workspace_owner_invariant();

        CREATE TRIGGER trg_guard_workspace_membership_update
            BEFORE UPDATE ON mmm.workspace_memberships
            FOR EACH ROW EXECUTE FUNCTION mmm.guard_workspace_membership_update();

        CREATE CONSTRAINT TRIGGER trg_check_wedding_families_w
            AFTER INSERT OR UPDATE OF lifecycle_status
            ON mmm.weddings
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION mmm.enforce_wedding_families_invariant();

        CREATE CONSTRAINT TRIGGER trg_check_wedding_families_f
            AFTER INSERT OR UPDATE OR DELETE
            ON mmm.families
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION mmm.enforce_wedding_families_invariant();

        CREATE TRIGGER trg_guard_family_immutability
            BEFORE UPDATE ON mmm.families
            FOR EACH ROW EXECUTE FUNCTION mmm.guard_family_immutability();

        CREATE TRIGGER trg_guard_family_membership_update
            BEFORE UPDATE ON mmm.family_memberships
            FOR EACH ROW EXECUTE FUNCTION mmm.guard_family_membership_update();

        CREATE CONSTRAINT TRIGGER trg_enforce_operation_context_closed
            AFTER INSERT ON mmm.operation_contexts
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION mmm.enforce_operation_context_closed();

        CREATE TRIGGER trg_record_workspace_ownership_history
            AFTER UPDATE OF current_owner_membership_id ON mmm.workspaces
            FOR EACH ROW EXECUTE FUNCTION mmm.record_workspace_ownership_history();

        CREATE TRIGGER trg_record_workspace_membership_event
            AFTER INSERT OR UPDATE OF status ON mmm.workspace_memberships
            FOR EACH ROW EXECUTE FUNCTION mmm.record_workspace_membership_event();

        CREATE TRIGGER trg_record_family_membership_event
            AFTER INSERT OR UPDATE OF status ON mmm.family_memberships
            FOR EACH ROW EXECUTE FUNCTION mmm.record_family_membership_event();

        CREATE TRIGGER trg_record_family_lifecycle_history
            AFTER INSERT OR UPDATE OF lifecycle_status ON mmm.families
            FOR EACH ROW EXECUTE FUNCTION mmm.record_family_lifecycle_history();
        """
    )

    # ------------------------------------------------------------------
    # 5. Approved business RPCs (owner: mmm_operation_executor, 6 funcs)
    #    Explicitly EXCLUDES end_family_membership (deferred),
    #    deactivate_family (DFR-03), ownership transfer (CFM-08).
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE FUNCTION mmm.create_workspace_with_owner(
            p_session_digest BYTEA,
            p_display_name VARCHAR(150),
            p_request_fingerprint BYTEA DEFAULT NULL
        )
        RETURNS TABLE (
            workspace_id UUID,
            display_name VARCHAR(150),
            lifecycle_status VARCHAR(20),
            current_owner_membership_id UUID
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_actor_uid UUID;
            v_now TIMESTAMPTZ;
            v_ws_id UUID;
            v_owner_mid UUID;
            v_ctx_id UUID;
        BEGIN
            SELECT v.derived_user_id
              INTO v_actor_uid
            FROM mmm.validate_session_for_operation(p_session_digest, TRUE) AS v;

            IF p_display_name IS NULL OR pg_catalog.btrim(p_display_name) = '' THEN
                RAISE EXCEPTION 'VALIDATION_ERROR' USING ERRCODE = '22023';
            END IF;

            v_now := pg_catalog.clock_timestamp();
            v_ws_id := pg_catalog.gen_random_uuid();
            v_owner_mid := pg_catalog.gen_random_uuid();

            v_ctx_id := mmm.open_operation_context(
                v_actor_uid,
                'workspace.record.create',
                v_ws_id,
                'workspace',
                v_ws_id,
                p_request_fingerprint
            );

            INSERT INTO mmm.workspaces (
                id, display_name, lifecycle_status, current_owner_membership_id,
                created_by_user_id, created_at, updated_at
            )
            VALUES (
                v_ws_id, p_display_name, 'ACTIVE', NULL,
                v_actor_uid, v_now, v_now
            );

            INSERT INTO mmm.workspace_memberships (
                id, workspace_id, user_id, status, joined_at,
                suspended_at, ended_at, created_at
            )
            VALUES (
                v_owner_mid, v_ws_id, v_actor_uid, 'ACTIVE', v_now,
                NULL, NULL, v_now
            );

            UPDATE mmm.workspaces AS ws
               SET current_owner_membership_id = v_owner_mid,
                   updated_at = v_now
             WHERE ws.id = v_ws_id;

            PERFORM mmm.close_operation_context(v_ctx_id);

            RETURN QUERY SELECT v_ws_id, p_display_name, 'ACTIVE'::VARCHAR(20), v_owner_mid;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.create_wedding_with_families(
            p_session_digest BYTEA,
            p_workspace_id UUID,
            p_display_name VARCHAR(200),
            p_bride_display_name VARCHAR(150) DEFAULT NULL,
            p_groom_display_name VARCHAR(150) DEFAULT NULL,
            p_wedding_date DATE DEFAULT NULL,
            p_timezone VARCHAR(64) DEFAULT 'UTC',
            p_request_fingerprint BYTEA DEFAULT NULL
        )
        RETURNS TABLE (
            wedding_id UUID,
            workspace_id UUID,
            lifecycle_status VARCHAR(20),
            bride_family_id UUID,
            groom_family_id UUID
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_actor_uid UUID;
            v_ws_status VARCHAR(20);
            v_owner_mid UUID;
            v_owner_uid UUID;
            v_owner_status VARCHAR(20);
            v_now TIMESTAMPTZ;
            v_wedding_id UUID;
            v_bride_fid UUID;
            v_groom_fid UUID;
            v_ctx_id UUID;
        BEGIN
            SELECT v.derived_user_id
              INTO v_actor_uid
            FROM mmm.validate_session_for_operation(p_session_digest, TRUE) AS v;

            IF p_display_name IS NULL OR pg_catalog.btrim(p_display_name) = ''
               OR p_timezone IS NULL OR pg_catalog.btrim(p_timezone) = '' THEN
                RAISE EXCEPTION 'VALIDATION_ERROR' USING ERRCODE = '22023';
            END IF;

            -- Lock workspace FOR UPDATE and verify owner (UDR-012 #6).
            SELECT ws.lifecycle_status, ws.current_owner_membership_id
              INTO v_ws_status, v_owner_mid
            FROM mmm.workspaces AS ws
            WHERE ws.id = p_workspace_id
            FOR UPDATE;

            IF v_ws_status IS NULL THEN
                RAISE EXCEPTION 'WORKSPACE_NOT_FOUND' USING ERRCODE = 'P0001';
            END IF;
            IF v_ws_status <> 'ACTIVE' THEN
                RAISE EXCEPTION 'WORKSPACE_INACTIVE' USING ERRCODE = 'P0001';
            END IF;

            SELECT wm.user_id, wm.status
              INTO v_owner_uid, v_owner_status
            FROM mmm.workspace_memberships AS wm
            WHERE wm.workspace_id = p_workspace_id
              AND wm.id = v_owner_mid
            FOR SHARE;

            IF v_owner_status IS DISTINCT FROM 'ACTIVE' OR v_owner_uid <> v_actor_uid THEN
                RAISE EXCEPTION 'PERMISSION_DENIED' USING ERRCODE = '42501';
            END IF;

            v_now := pg_catalog.clock_timestamp();
            v_wedding_id := pg_catalog.gen_random_uuid();
            v_bride_fid := pg_catalog.gen_random_uuid();
            v_groom_fid := pg_catalog.gen_random_uuid();

            v_ctx_id := mmm.open_operation_context(
                v_actor_uid,
                'wedding.record.create',
                p_workspace_id,
                'wedding',
                v_wedding_id,
                p_request_fingerprint
            );

            INSERT INTO mmm.weddings (
                id, workspace_id, display_name, bride_display_name, groom_display_name,
                wedding_date, timezone, lifecycle_status, created_by_user_id,
                created_at, updated_at
            )
            VALUES (
                v_wedding_id, p_workspace_id, p_display_name,
                p_bride_display_name, p_groom_display_name,
                p_wedding_date, p_timezone, 'ACTIVE', v_actor_uid, v_now, v_now
            );

            INSERT INTO mmm.wedding_settings (
                id, wedding_id, default_language, timezone,
                guest_access_enabled, created_at, updated_at
            )
            VALUES (
                pg_catalog.gen_random_uuid(), v_wedding_id, 'en', p_timezone,
                FALSE, v_now, v_now
            );

            INSERT INTO mmm.families (
                id, wedding_id, family_type, display_name, lifecycle_status,
                created_by_user_id, created_at, updated_at
            )
            VALUES
                (
                    v_bride_fid, v_wedding_id, 'BRIDE', 'Bride''s Family', 'ACTIVE',
                    v_actor_uid, v_now, v_now
                ),
                (
                    v_groom_fid, v_wedding_id, 'GROOM', 'Groom''s Family', 'ACTIVE',
                    v_actor_uid, v_now, v_now
                );

            PERFORM mmm.close_operation_context(v_ctx_id);

            RETURN QUERY SELECT
                v_wedding_id, p_workspace_id, 'ACTIVE'::VARCHAR(20), v_bride_fid, v_groom_fid;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.suspend_workspace_membership(
            p_session_digest BYTEA,
            p_workspace_id UUID,
            p_membership_id UUID,
            p_reason TEXT DEFAULT NULL,
            p_request_fingerprint BYTEA DEFAULT NULL
        )
        RETURNS TABLE (
            id UUID,
            status VARCHAR(20),
            suspended_at TIMESTAMPTZ
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_actor_uid UUID;
            v_ws_status VARCHAR(20);
            v_owner_mid UUID;
            v_owner_uid UUID;
            v_owner_status VARCHAR(20);
            v_target_status VARCHAR(20);
            v_now TIMESTAMPTZ;
            v_ctx_id UUID;
        BEGIN
            SELECT v.derived_user_id
              INTO v_actor_uid
            FROM mmm.validate_session_for_operation(p_session_digest, TRUE) AS v;

            SELECT ws.lifecycle_status, ws.current_owner_membership_id
              INTO v_ws_status, v_owner_mid
            FROM mmm.workspaces AS ws
            WHERE ws.id = p_workspace_id
            FOR UPDATE;

            IF v_ws_status IS NULL THEN
                RAISE EXCEPTION 'WORKSPACE_NOT_FOUND' USING ERRCODE = 'P0001';
            END IF;

            SELECT wm.user_id, wm.status
              INTO v_owner_uid, v_owner_status
            FROM mmm.workspace_memberships AS wm
            WHERE wm.workspace_id = p_workspace_id
              AND wm.id = v_owner_mid
            FOR SHARE;

            IF v_owner_status IS DISTINCT FROM 'ACTIVE' OR v_owner_uid <> v_actor_uid THEN
                RAISE EXCEPTION 'PERMISSION_DENIED' USING ERRCODE = '42501';
            END IF;

            IF p_membership_id = v_owner_mid AND v_ws_status = 'ACTIVE' THEN
                RAISE EXCEPTION 'OWNER_MEMBERSHIP_CANNOT_BE_SUSPENDED_OR_ENDED'
                    USING ERRCODE = '23514';
            END IF;

            SELECT wm.status
              INTO v_target_status
            FROM mmm.workspace_memberships AS wm
            WHERE wm.workspace_id = p_workspace_id
              AND wm.id = p_membership_id
            FOR UPDATE;

            IF v_target_status IS NULL THEN
                RAISE EXCEPTION 'MEMBERSHIP_NOT_FOUND' USING ERRCODE = 'P0001';
            END IF;
            IF v_target_status <> 'ACTIVE' THEN
                RAISE EXCEPTION 'MEMBERSHIP_CONFLICT' USING ERRCODE = '23514';
            END IF;

            v_now := pg_catalog.clock_timestamp();
            v_ctx_id := mmm.open_operation_context(
                v_actor_uid,
                'workspace.member.suspend',
                p_workspace_id,
                'workspace_membership',
                p_membership_id,
                p_request_fingerprint
            );

            -- DFR-16: linked family_memberships remain ACTIVE unchanged.
            UPDATE mmm.workspace_memberships AS wm
               SET status = 'SUSPENDED',
                   suspended_at = v_now,
                   ended_at = NULL
             WHERE wm.id = p_membership_id
               AND wm.workspace_id = p_workspace_id;

            PERFORM mmm.close_operation_context(v_ctx_id);

            RETURN QUERY SELECT p_membership_id, 'SUSPENDED'::VARCHAR(20), v_now;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.restore_workspace_membership(
            p_session_digest BYTEA,
            p_workspace_id UUID,
            p_membership_id UUID,
            p_reason TEXT DEFAULT NULL,
            p_request_fingerprint BYTEA DEFAULT NULL
        )
        RETURNS TABLE (
            id UUID,
            status VARCHAR(20)
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_actor_uid UUID;
            v_ws_status VARCHAR(20);
            v_owner_mid UUID;
            v_owner_uid UUID;
            v_owner_status VARCHAR(20);
            v_target_status VARCHAR(20);
            v_ctx_id UUID;
        BEGIN
            SELECT v.derived_user_id
              INTO v_actor_uid
            FROM mmm.validate_session_for_operation(p_session_digest, TRUE) AS v;

            SELECT ws.lifecycle_status, ws.current_owner_membership_id
              INTO v_ws_status, v_owner_mid
            FROM mmm.workspaces AS ws
            WHERE ws.id = p_workspace_id
            FOR UPDATE;

            IF v_ws_status IS NULL THEN
                RAISE EXCEPTION 'WORKSPACE_NOT_FOUND' USING ERRCODE = 'P0001';
            END IF;

            SELECT wm.user_id, wm.status
              INTO v_owner_uid, v_owner_status
            FROM mmm.workspace_memberships AS wm
            WHERE wm.workspace_id = p_workspace_id
              AND wm.id = v_owner_mid
            FOR SHARE;

            IF v_owner_status IS DISTINCT FROM 'ACTIVE' OR v_owner_uid <> v_actor_uid THEN
                RAISE EXCEPTION 'PERMISSION_DENIED' USING ERRCODE = '42501';
            END IF;

            SELECT wm.status
              INTO v_target_status
            FROM mmm.workspace_memberships AS wm
            WHERE wm.workspace_id = p_workspace_id
              AND wm.id = p_membership_id
            FOR UPDATE;

            IF v_target_status IS NULL THEN
                RAISE EXCEPTION 'MEMBERSHIP_NOT_FOUND' USING ERRCODE = 'P0001';
            END IF;
            IF v_target_status = 'ENDED' THEN
                RAISE EXCEPTION 'MEMBERSHIP_PERIOD_ENDED' USING ERRCODE = '23514';
            END IF;
            IF v_target_status <> 'SUSPENDED' THEN
                RAISE EXCEPTION 'MEMBERSHIP_CONFLICT' USING ERRCODE = '23514';
            END IF;

            v_ctx_id := mmm.open_operation_context(
                v_actor_uid,
                'workspace.member.restore',
                p_workspace_id,
                'workspace_membership',
                p_membership_id,
                p_request_fingerprint
            );

            -- DFR-16: restores eligibility of existing ACTIVE family_memberships; none created.
            UPDATE mmm.workspace_memberships AS wm
               SET status = 'ACTIVE',
                   suspended_at = NULL,
                   ended_at = NULL
             WHERE wm.id = p_membership_id
               AND wm.workspace_id = p_workspace_id;

            PERFORM mmm.close_operation_context(v_ctx_id);

            RETURN QUERY SELECT p_membership_id, 'ACTIVE'::VARCHAR(20);
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.end_workspace_membership(
            p_session_digest BYTEA,
            p_workspace_id UUID,
            p_membership_id UUID,
            p_reason TEXT DEFAULT NULL,
            p_request_fingerprint BYTEA DEFAULT NULL
        )
        RETURNS TABLE (
            id UUID,
            status VARCHAR(20),
            ended_at TIMESTAMPTZ
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_actor_uid UUID;
            v_ws_status VARCHAR(20);
            v_owner_mid UUID;
            v_owner_uid UUID;
            v_owner_status VARCHAR(20);
            v_target_status VARCHAR(20);
            v_now TIMESTAMPTZ;
            v_ctx_id UUID;
        BEGIN
            SELECT v.derived_user_id
              INTO v_actor_uid
            FROM mmm.validate_session_for_operation(p_session_digest, TRUE) AS v;

            SELECT ws.lifecycle_status, ws.current_owner_membership_id
              INTO v_ws_status, v_owner_mid
            FROM mmm.workspaces AS ws
            WHERE ws.id = p_workspace_id
            FOR UPDATE;

            IF v_ws_status IS NULL THEN
                RAISE EXCEPTION 'WORKSPACE_NOT_FOUND' USING ERRCODE = 'P0001';
            END IF;

            SELECT wm.user_id, wm.status
              INTO v_owner_uid, v_owner_status
            FROM mmm.workspace_memberships AS wm
            WHERE wm.workspace_id = p_workspace_id
              AND wm.id = v_owner_mid
            FOR SHARE;

            IF v_owner_status IS DISTINCT FROM 'ACTIVE' OR v_owner_uid <> v_actor_uid THEN
                RAISE EXCEPTION 'PERMISSION_DENIED' USING ERRCODE = '42501';
            END IF;

            IF p_membership_id = v_owner_mid AND v_ws_status = 'ACTIVE' THEN
                RAISE EXCEPTION 'OWNER_MEMBERSHIP_CANNOT_BE_SUSPENDED_OR_ENDED'
                    USING ERRCODE = '23514';
            END IF;

            SELECT wm.status
              INTO v_target_status
            FROM mmm.workspace_memberships AS wm
            WHERE wm.workspace_id = p_workspace_id
              AND wm.id = p_membership_id
            FOR UPDATE;

            IF v_target_status IS NULL THEN
                RAISE EXCEPTION 'MEMBERSHIP_NOT_FOUND' USING ERRCODE = 'P0001';
            END IF;
            IF v_target_status = 'ENDED' THEN
                RAISE EXCEPTION 'MEMBERSHIP_PERIOD_ENDED' USING ERRCODE = '23514';
            END IF;

            v_now := pg_catalog.clock_timestamp();
            v_ctx_id := mmm.open_operation_context(
                v_actor_uid,
                'workspace.member.end',
                p_workspace_id,
                'workspace_membership',
                p_membership_id,
                p_request_fingerprint
            );

            -- DFR-15 Option C: linked family_memberships remain ACTIVE unchanged;
            -- zero WORKSPACE_MEMBERSHIP_ENDED events are emitted.
            UPDATE mmm.workspace_memberships AS wm
               SET status = 'ENDED',
                   suspended_at = NULL,
                   ended_at = v_now
             WHERE wm.id = p_membership_id
               AND wm.workspace_id = p_workspace_id;

            PERFORM mmm.close_operation_context(v_ctx_id);

            RETURN QUERY SELECT p_membership_id, 'ENDED'::VARCHAR(20), v_now;
        END;
        $$
        """
    )

    op.execute(
        """
        CREATE FUNCTION mmm.add_family_membership(
            p_session_digest BYTEA,
            p_wedding_id UUID,
            p_family_id UUID,
            p_workspace_membership_id UUID,
            p_target_user_id UUID,
            p_request_fingerprint BYTEA DEFAULT NULL
        )
        RETURNS TABLE (
            id UUID,
            workspace_id UUID,
            workspace_membership_id UUID,
            user_id UUID,
            wedding_id UUID,
            family_id UUID,
            status VARCHAR(20)
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, mmm, pg_temp
        AS $$
        DECLARE
            v_actor_uid UUID;
            v_ws_id UUID;
            v_ws_status VARCHAR(20);
            v_owner_mid UUID;
            v_owner_uid UUID;
            v_owner_status VARCHAR(20);
            v_w_status VARCHAR(20);
            v_f_status VARCHAR(20);
            v_target_u_status VARCHAR(20);
            v_target_u_verified TIMESTAMPTZ;
            v_target_wm_status VARCHAR(20);
            v_target_wm_uid UUID;
            v_now TIMESTAMPTZ;
            v_fm_id UUID;
            v_ctx_id UUID;
        BEGIN
            SELECT v.derived_user_id
              INTO v_actor_uid
            FROM mmm.validate_session_for_operation(p_session_digest, TRUE) AS v;

            -- Target user check via mmm_auth_executor helper (zero UPDATE grant on mmm.users).
            SELECT u.account_status, u.email_verified_at
              INTO v_target_u_status, v_target_u_verified
            FROM mmm.lock_eligible_user_for_operation(p_target_user_id) AS u;

            IF v_target_u_status IS DISTINCT FROM 'ACTIVE' OR v_target_u_verified IS NULL THEN
                RAISE EXCEPTION 'TARGET_USER_NOT_ELIGIBLE' USING ERRCODE = 'P0001';
            END IF;

            SELECT w.workspace_id INTO v_ws_id
            FROM mmm.weddings AS w
            WHERE w.id = p_wedding_id;

            IF v_ws_id IS NULL THEN
                RAISE EXCEPTION 'WEDDING_NOT_FOUND' USING ERRCODE = 'P0001';
            END IF;

            -- Lock order: workspace -> wedding -> family -> memberships.
            SELECT ws.lifecycle_status, ws.current_owner_membership_id
              INTO v_ws_status, v_owner_mid
            FROM mmm.workspaces AS ws
            WHERE ws.id = v_ws_id
            FOR SHARE;

            IF v_ws_status IS DISTINCT FROM 'ACTIVE' THEN
                RAISE EXCEPTION 'WORKSPACE_INACTIVE' USING ERRCODE = 'P0001';
            END IF;

            SELECT w.lifecycle_status
              INTO v_w_status
            FROM mmm.weddings AS w
            WHERE w.id = p_wedding_id
              AND w.workspace_id = v_ws_id
            FOR SHARE;

            IF v_w_status IS DISTINCT FROM 'ACTIVE' THEN
                RAISE EXCEPTION 'WEDDING_NOT_ACTIVE' USING ERRCODE = 'P0001';
            END IF;

            -- DFR-03 deferred: mmm_operation_executor has no UPDATE on mmm.families,
            -- so PG disallows FOR SHARE here; read lifecycle_status directly.
            SELECT f.lifecycle_status
              INTO v_f_status
            FROM mmm.families AS f
            WHERE f.id = p_family_id
              AND f.wedding_id = p_wedding_id;

            IF v_f_status IS DISTINCT FROM 'ACTIVE' THEN
                RAISE EXCEPTION 'FAMILY_NOT_FOUND' USING ERRCODE = 'P0001';
            END IF;

            -- Phase 2 foundation authorizes active WORKSPACE_OWNER only until Phase 3 (0003)
            -- introduces scoped COUPLE_ADMIN role assignment tables (fail closed).
            SELECT wm.user_id, wm.status
              INTO v_owner_uid, v_owner_status
            FROM mmm.workspace_memberships AS wm
            WHERE wm.workspace_id = v_ws_id
              AND wm.id = v_owner_mid
            FOR SHARE;

            IF v_owner_status IS DISTINCT FROM 'ACTIVE' OR v_owner_uid <> v_actor_uid THEN
                RAISE EXCEPTION 'PERMISSION_DENIED' USING ERRCODE = '42501';
            END IF;

            SELECT wm.user_id, wm.status
              INTO v_target_wm_uid, v_target_wm_status
            FROM mmm.workspace_memberships AS wm
            WHERE wm.workspace_id = v_ws_id
              AND wm.id = p_workspace_membership_id
            FOR SHARE;

            IF v_target_wm_status IS DISTINCT FROM 'ACTIVE'
               OR v_target_wm_uid IS DISTINCT FROM p_target_user_id THEN
                RAISE EXCEPTION 'MEMBERSHIP_CONFLICT' USING ERRCODE = '23514';
            END IF;

            v_now := pg_catalog.clock_timestamp();
            v_fm_id := pg_catalog.gen_random_uuid();

            v_ctx_id := mmm.open_operation_context(
                v_actor_uid,
                'family.member.add',
                v_ws_id,
                'family_membership',
                v_fm_id,
                p_request_fingerprint
            );

            INSERT INTO mmm.family_memberships (
                id, workspace_id, workspace_membership_id, user_id,
                wedding_id, family_id, status, joined_at, ended_at, created_at
            )
            VALUES (
                v_fm_id, v_ws_id, p_workspace_membership_id, p_target_user_id,
                p_wedding_id, p_family_id, 'ACTIVE', v_now, NULL, v_now
            );

            PERFORM mmm.close_operation_context(v_ctx_id);

            RETURN QUERY SELECT
                v_fm_id,
                v_ws_id,
                p_workspace_membership_id,
                p_target_user_id,
                p_wedding_id,
                p_family_id,
                'ACTIVE'::VARCHAR(20);
        END;
        $$
        """
    )

    # Apply least-privilege EXECUTE ACLs BEFORE transferring ownership (INHERIT FALSE safe).
    op_internal_sigs = [
        "mmm.open_operation_context(UUID, VARCHAR, UUID, VARCHAR, UUID, BYTEA)",
        "mmm.close_operation_context(UUID)",
        "mmm.enforce_operation_context_closed()",
        "mmm.has_effective_family_access(UUID, UUID, UUID)",
    ]
    for sig in op_internal_sigs:
        op.execute(f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC, mmm_app, mmm_auth_app")
        op.execute(f"ALTER FUNCTION {sig} OWNER TO mmm_operation_executor")

    read_ctx_sig = "mmm.read_current_operation_context()"
    op.execute(f"REVOKE ALL ON FUNCTION {read_ctx_sig} FROM PUBLIC, mmm_app, mmm_auth_app")
    op.execute(f"GRANT EXECUTE ON FUNCTION {read_ctx_sig} TO mmm_history_writer")
    op.execute(f"ALTER FUNCTION {read_ctx_sig} OWNER TO mmm_operation_executor")

    history_trigger_sigs = [
        "mmm.enforce_workspace_owner_invariant()",
        "mmm.guard_workspace_membership_update()",
        "mmm.enforce_wedding_families_invariant()",
        "mmm.guard_family_immutability()",
        "mmm.guard_family_membership_update()",
        "mmm.record_workspace_ownership_history()",
        "mmm.record_workspace_membership_event()",
        "mmm.record_family_membership_event()",
        "mmm.record_family_lifecycle_history()",
    ]
    for sig in history_trigger_sigs:
        op.execute(f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC, mmm_app, mmm_auth_app")
        op.execute(f"ALTER FUNCTION {sig} OWNER TO mmm_history_writer")

    app_rpc_sigs = [
        "mmm.create_workspace_with_owner(BYTEA, VARCHAR, BYTEA)",
        "mmm.create_wedding_with_families(BYTEA, UUID, VARCHAR, VARCHAR, VARCHAR, DATE, VARCHAR, BYTEA)",  # noqa: E501
        "mmm.suspend_workspace_membership(BYTEA, UUID, UUID, TEXT, BYTEA)",
        "mmm.restore_workspace_membership(BYTEA, UUID, UUID, TEXT, BYTEA)",
        "mmm.end_workspace_membership(BYTEA, UUID, UUID, TEXT, BYTEA)",
        "mmm.add_family_membership(BYTEA, UUID, UUID, UUID, UUID, BYTEA)",
    ]
    for sig in app_rpc_sigs:
        op.execute(f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC, mmm_auth_app")
        op.execute(f"GRANT EXECUTE ON FUNCTION {sig} TO mmm_app")
        op.execute(f"ALTER FUNCTION {sig} OWNER TO mmm_operation_executor")


def downgrade() -> None:
    for sig in [
        "mmm.add_family_membership(BYTEA, UUID, UUID, UUID, UUID, BYTEA)",
        "mmm.end_workspace_membership(BYTEA, UUID, UUID, TEXT, BYTEA)",
        "mmm.restore_workspace_membership(BYTEA, UUID, UUID, TEXT, BYTEA)",
        "mmm.suspend_workspace_membership(BYTEA, UUID, UUID, TEXT, BYTEA)",
        "mmm.create_wedding_with_families(BYTEA, UUID, VARCHAR, VARCHAR, VARCHAR, DATE, VARCHAR, BYTEA)",  # noqa: E501
        "mmm.create_workspace_with_owner(BYTEA, VARCHAR, BYTEA)",
        "mmm.has_effective_family_access(UUID, UUID, UUID)",
        "mmm.read_current_operation_context()",
        "mmm.close_operation_context(UUID)",
        "mmm.open_operation_context(UUID, VARCHAR, UUID, VARCHAR, UUID, BYTEA)",
    ]:
        op.execute(f"DROP FUNCTION IF EXISTS {sig}")

    op.execute("DROP TABLE IF EXISTS mmm.operation_contexts")
    op.execute("DROP TABLE IF EXISTS mmm.family_lifecycle_history")
    op.execute("DROP TABLE IF EXISTS mmm.family_membership_events")
    op.execute("DROP TABLE IF EXISTS mmm.family_memberships")
    op.execute("DROP TABLE IF EXISTS mmm.families")
    op.execute("DROP TABLE IF EXISTS mmm.wedding_settings")
    op.execute("DROP TABLE IF EXISTS mmm.weddings")
    op.execute("DROP TABLE IF EXISTS mmm.workspace_membership_events")
    op.execute("DROP TABLE IF EXISTS mmm.workspace_ownership_history")

    op.execute(
        "ALTER TABLE IF EXISTS mmm.workspaces DROP CONSTRAINT IF EXISTS fk_workspaces_current_owner"
    )
    op.execute("DROP TABLE IF EXISTS mmm.workspace_memberships")
    op.execute("DROP TABLE IF EXISTS mmm.workspaces")

    for sig in [
        "mmm.record_family_lifecycle_history()",
        "mmm.record_family_membership_event()",
        "mmm.record_workspace_membership_event()",
        "mmm.record_workspace_ownership_history()",
        "mmm.enforce_operation_context_closed()",
        "mmm.guard_family_membership_update()",
        "mmm.guard_family_immutability()",
        "mmm.enforce_wedding_families_invariant()",
        "mmm.guard_workspace_membership_update()",
        "mmm.enforce_workspace_owner_invariant()",
    ]:
        op.execute(f"DROP FUNCTION IF EXISTS {sig}")
