# Database Bootstrap and Migration Specification v1.0

**Prepared:** 2026-12-27  
**Status:** Specification draft for review (**no SQL executed, no roles/databases/migrations created**).  
**Target:** Native Windows · PostgreSQL `18.7` (`postgresql-x64-18`) · Port `5434` · No Docker · ₹0 additional dev spend · Synthetic data only.  
**Related:** `docs/architecture/Physical-Database-Design-v1.0.md`, `docs/architecture/Unresolved-Decisions-and-Approval-Register-v1.0.md`.

---

## 1. Environment Isolation Rules (Mandatory)

- **Target cluster ONLY:** PostgreSQL `18.7` Windows service `postgresql-x64-18`, expected port `5434` (confirm port against running PG 18 cluster before any bootstrap; never assume).
- **Untouched installations:** Existing **PostgreSQL 14** and **PostgreSQL 19** installations, services, data directories, roles, and ports **must remain completely untouched**.
- **No Docker:** All setup and tests run natively on Windows PowerShell using `psql.exe` from `C:\Program Files\PostgreSQL\18\bin` (explicit path so PG 14/19 binaries are never accidentally invoked).
- **Zero credentials in Git / logs / command history:** Bootstrap administrator passwords and role passwords are entered interactively or via local ignored secrets — never placed in `.env.example`, Git, CI, chat transcripts, or documentation.

---

## 2. Clear Boundary: Bootstrap Operations vs. Alembic-Managed Changes

| Category | Authority | Performed By | Stored In |
|---|---|---|---|
| **Bootstrap (one-time per cluster/DB)** | Create project DB (`make_my_marriage_dev`), create 7 project roles (`mmm_schema_owner`, `mmm_migrator`, `mmm_app`, `mmm_auth_app`, `mmm_operation_executor`, `mmm_auth_executor`, `mmm_history_writer`), create `mmm` schema owned by `mmm_schema_owner`, revoke `PUBLIC` DB/schema privileges, grant DB `CONNECT` to login roles | Manual **bootstrap administrator** (superuser/CREATEROLE, outside app & CI) | Reviewed runbook + external operator audit log (outside DB) |
| **Temporary migration elevation** | Grant temporary `SET TRUE, INHERIT FALSE, ADMIN FALSE` edges + temporary schema `CREATE` to target function owners for a migration window; **revoke and verify immediately after** | Manual **bootstrap administrator** | External operator audit log (actor, grantor, timestamp, revision, verification) |
| **Schema & object lifecycle** | All tables, columns, `CHECK`s, FKs, deferred constraints, partial unique indexes, triggers, `SECURITY DEFINER` functions, ownership transfers, per-table/column/function `GRANT` & `REVOKE`, `ALTER DEFAULT PRIVILEGES` | **Alembic ONLY** (`services/api/alembic/`), connected as `mmm_migrator` acting via `SET ROLE mmm_schema_owner` | Version-controlled revisions in `services/api/alembic/versions/` |

> **Hard rule:** Never run manual schema DDL in `psql` or pgAdmin outside Alembic. Never let FastAPI (`mmm_app` or `mmm_auth_app`) create databases, roles, schemas, or tables.

---

## 3. Bootstrap Sequence (Logical Steps — Not Executed)

*Executed ONLY after explicit user authorization for Phase 2.*

1. **Pre-flight cluster check (read-only):** Verify `C:\Program Files\PostgreSQL\18\bin\psql.exe --version` is `18.7`, confirm connected server reports PostgreSQL `18.7` on port `5434`, and verify target DB name (`make_my_marriage_dev`) does not collide with PG 14/19 or existing data.
2. **Create 7 roles** (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS`):
   - `NOLOGIN`: `mmm_schema_owner`, `mmm_operation_executor`, `mmm_auth_executor`, `mmm_history_writer`.
   - `LOGIN` (distinct strong passwords, stored only in ignored local `services/api/.env`): `mmm_migrator`, `mmm_app`, `mmm_auth_app`.
3. **Create database** `make_my_marriage_dev` owned by `mmm_schema_owner` (or reassign owner to `mmm_schema_owner` — never owned by runtime roles).
4. **Revoke `PUBLIC` defaults** on database `make_my_marriage_dev` (`CONNECT`, `TEMPORARY`, `CREATE`) and schema `public` (`CREATE`, `USAGE`). Grant `CONNECT` only to `mmm_migrator`, `mmm_app`, `mmm_auth_app`.
5. **Create schema `mmm`** with `AUTHORIZATION mmm_schema_owner`. Grant `USAGE` (no permanent `CREATE`) on `mmm` to `mmm_app`, `mmm_auth_app`, `mmm_operation_executor`, `mmm_auth_executor`, `mmm_history_writer`.
6. **Verify zero unintended memberships/grants** before opening the first Alembic migration window.
7. **Idempotency / safe repeatability:** Bootstrap checks catalog state (`pg_roles`, `pg_database`, `pg_namespace`) before creating each object; fails closed if an existing role/DB has unexpected owner or attributes (never silently alters pre-existing objects).

---

## 4. Temporary Migration Elevation & Function-Owner Handoff Protocol

PostgreSQL 18 requires two prerequisites for `ALTER FUNCTION ... OWNER TO <target_owner>`:
1. The current owner (`mmm_schema_owner`) must be able to `SET ROLE` to `<target_owner>`.
2. `<target_owner>` must hold `CREATE` on schema `mmm` at the moment of transfer.

### Controlled Migration Window (6 Steps)
1. **Operator log start:** Bootstrap admin records DB name, target Alembic revision, operator, approver, reason, and start timestamp outside app-writable tables.
2. **Grant temporary edges (PG 18 explicit role-membership options):**
   - `mmm_schema_owner` to `mmm_migrator` with `SET TRUE, INHERIT FALSE, ADMIN FALSE`.
   - Target function owner(s) (`mmm_auth_executor`, `mmm_operation_executor`, `mmm_history_writer`) to `mmm_schema_owner` with `SET TRUE, INHERIT FALSE, ADMIN FALSE`.
   - Temporary `CREATE` on schema `mmm` to each target function owner receiving new functions in this revision.
   - *(Optionally re-enable `LOGIN` on `mmm_migrator` if disabled between windows.)*
3. **Alembic `env.py` identity guard:** Connects using **only** `MMM_MIGRATION_DB_*`. Executes `SET ROLE mmm_schema_owner`. Asserts `session_user = 'mmm_migrator'` AND `current_user = 'mmm_schema_owner'`. **Aborts before any DDL** if either fails.
4. **Execute reviewed revision:** Creates tables/indexes/triggers/functions, sets `SECURITY DEFINER` + `SET search_path = pg_catalog, mmm, pg_temp`, installs triggers while creator holds `EXECUTE`, applies explicit `REVOKE ALL` / `GRANT EXECUTE` **BEFORE** `ALTER FUNCTION ... OWNER TO <role>` (required for `INHERIT FALSE` safety in PG `18.7`; PostgreSQL preserves ACLs across ownership transfer), and applies `ALTER DEFAULT PRIVILEGES` under `mmm_schema_owner`.
5. **Catalog verification:** Confirm owners, `SECURITY DEFINER`, `search_path`, trigger bindings, exact ACLs, absence of `PUBLIC` grants, and expected `alembic_version`.
6. **Mandatory cleanup & verification:** Bootstrap admin revokes temporary schema `CREATE` from function owners and revokes all temporary role-membership edges (optionally disables `mmm_migrator` login). Re-query `pg_auth_members` and `pg_namespace.nspacl` to verify **zero** leftover temporary grants/edges, and close the external operator audit entry.

> **Cluster-global scope warning:** PostgreSQL role memberships (`pg_auth_members`) are **cluster-global**, not database-local. Temporary `SET ROLE` edges granted for either a development migration or a disposable test run are active across the entire PG `18.7` cluster until revoked. Always check `pg_auth_members` is empty before opening a window, reverse-revoke partial grants on error, and re-verify after closing.

### Failure & Crash Recovery
- **Normal exception:** Alembic rolls back its open transaction and disconnects; bootstrap admin **still** executes step 6 revocation and verifies catalogs.
- **Process / host crash:** PostgreSQL role memberships **do not auto-expire** (a Python `finally` block is **not** crash-safe). Before retrying or resuming traffic: disable `mmm_migrator` login, revoke all temporary edges & schema `CREATE`, inspect `alembic_version` and object/function owners, reconcile against operator log, then decide repair/restore.

---

## 5. Ownership & Default Privileges Strategy

- **`mmm_schema_owner`** owns schema `mmm`, all tables, indexes, constraints, ordinary views/types, and `alembic_version`.
- **`ALTER DEFAULT PRIVILEGES FOR ROLE mmm_schema_owner IN SCHEMA mmm`:**
  - `REVOKE ALL ON TABLES FROM PUBLIC`
  - `REVOKE ALL ON SEQUENCES FROM PUBLIC`
  - `REVOKE ALL ON FUNCTIONS FROM PUBLIC`
- Zero automatic grants to `mmm_app` or `mmm_auth_app`. Every single table/column/function grant is written explicitly inside its reviewed Alembic revision.
- Later **replacement** (`CREATE OR REPLACE`) of a function owned by `mmm_auth_executor`, `mmm_operation_executor`, or `mmm_history_writer` requires a separately reviewed window granting temporary `SET ROLE` to that owner and revoking immediately afterward.

---

## 6. Development Configuration & Environment Variables

### Existing Variables (Implemented in Phase 1 — Do Not Mix Roles)
- Root `.env` (shared non-secret local defaults): `MMM_DB_HOST=localhost`, `MMM_DB_PORT=5434`, `MMM_DB_NAME=make_my_marriage_dev`, `MMM_DB_USER=mmm_app`, `MMM_WEB_ORIGIN=http://localhost:3000`.
- `services/api/.env` (API-only overrides & secrets — Git-ignored):
  - `MMM_DB_PASSWORD` (runtime `mmm_app`)
  - `MMM_MIGRATION_DB_HOST`, `MMM_MIGRATION_DB_PORT`, `MMM_MIGRATION_DB_NAME`, `MMM_MIGRATION_DB_USER=mmm_migrator`, `MMM_MIGRATION_DB_PASSWORD` (Alembic only; no fallback).
- `apps/web/.env.local` (server-only): `API_INTERNAL_BASE_URL=http://127.0.0.1:8000` (never `NEXT_PUBLIC_`).

### Planned Addition for Phase 2 (`UDR-001` Approved 7-Role Split)
Add to `services/api/.env.example` / `services/api/.env` and a **separate** `AuthSettings` / engine pool (never falling back to `MMM_DB_*` or `MMM_MIGRATION_DB_*`):
- `MMM_AUTH_DB_HOST=localhost`
- `MMM_AUTH_DB_PORT=5434`
- `MMM_AUTH_DB_NAME=make_my_marriage_dev`
- `MMM_AUTH_DB_USER=mmm_auth_app`
- `MMM_AUTH_DB_PASSWORD=<separate-local-secret>`

*(Do NOT create `.env` files or edit `config.py` until Phase 2 implementation is authorized.)*

---

## 7. Migration Ordering & Rollback Strategy

### Phase 2–4 Revision Sequence
| Revision | Contents | Notes |
|---|---|---|
| `0001_foundation_identity_auth` | `users` (PK `gen_random_uuid()`; strict `email_verified_at` CHECK: `NULL` iff `PENDING_EMAIL`, required non-null for `ACTIVE`/`SUSPENDED`/`LOCKED`/`DEACTIVATED`), `user_sessions`, `email_verification_challenges`, `password_reset_challenges`, auth functions (`mmm_auth_executor`), `validate_session_for_operation`, auth ACLs | First deployable slice; `register_pending_user_with_verification` & `issue_*` return `(should_send: BOOLEAN)` only |
| `0002_foundation_workspace_wedding_family` | **11 tables** (15 distinct physical tables total with `0001`): `workspaces` (nullable owner ptr), `workspace_memberships` (candidate keys + `IN ('ACTIVE','SUSPENDED')` open-period index), deferred `fk_workspaces_current_owner`, `workspace_ownership_history`, `workspace_membership_events`, `weddings`, `wedding_settings`, `families`, `family_memberships` (3 composite FKs + **`uq_family_memberships_active_period`: `UNIQUE (family_id, workspace_membership_id) WHERE status = 'ACTIVE'`** — **approved `DFR-15` Option C [`ENDED`]**, 2026-12-28), `family_membership_events` (`fk_family_member_events_fm`; **no `WORKSPACE_MEMBERSHIP_ENDED` cause**; `'DIRECT_END'` reserved only), `family_lifecycle_history`, `operation_contexts` (**`workspace_id UUID NOT NULL`**, ephemeral, no FK), deferred invariant triggers, history triggers (`mmm_history_writer`; `enforce_operation_context_closed` owned by `mmm_operation_executor`), business functions (`mmm_operation_executor` — **NO `end_family_membership` `EXECUTE` grant**; enforces effective-access predicate `fm/wm/f/w/ws = 'ACTIVE'` with `wm` locking for both `DFR-15` [`ENDED`] and `DFR-16` [`SUSPENDED`]; `add_family_membership` fails closed to `WORKSPACE_OWNER` until `0003`), ACLs | Resolves circular owner FK cleanly; preserves linked `ACTIVE` family memberships on both `ENDED` (`DFR-15`) and `SUSPENDED` (`DFR-16`) without auto-termination |
| `0003_authz_core` *(Phase 3)* | `roles`, `permissions`, `role_permission_grants`, `wedding_role_assignments`, `scoped_role_assignments`, `access_decision_audit`, `audit_events` + seed approved canonical 3-segment roles/codes (`UDR-012` approved) | Only approved roles/permissions; no public `family.create` or direct family-membership termination |

### Rollback Strategy
- Development / disposable test DB: reversible `downgrade()` where safe, verified by `upgrade head → downgrade → upgrade head` on a disposable DB only. **Privilege note:** dropping functions transferred to `mmm_auth_executor`, `mmm_operation_executor`, or `mmm_history_writer` requires running `downgrade()` inside a temporary elevation window with `SET ROLE` (under `INHERIT FALSE`, `mmm_schema_owner` cannot drop functions it no longer owns without assuming the function owner).
- Production / real data: **prefer forward-fix migrations** over destructive `downgrade()`. Irreversible migrations require a verified backup + tested restore plan beforehand.

---

## 8. Read-Only Verification Commands (Checklist for Phase 2 Execution)

When Phase 2 is authorized, verify using `C:\Program Files\PostgreSQL\18\bin\psql.exe` (never modifying data):
1. Server version & port: `SELECT version(), inet_server_port();` → confirms `PostgreSQL 18.7` and `5434`.
2. Roles & attributes: inspect `pg_roles` (`rolsuper`, `rolcreatedb`, `rolcreaterole`, `rolcanlogin`, `rolbypassrls`) for all 7 `mmm_*` roles.
3. Temporary role edges cleared: inspect `pg_auth_members` joined to `pg_roles` → confirm **zero** edges among `mmm_*` roles outside an active migration window.
4. Schema/table/function owners & `SECURITY DEFINER`: inspect `pg_namespace`, `pg_class`, `pg_proc` (`prosecdef`, `proconfig` contains `search_path=pg_catalog, mmm, pg_temp`).
5. Privilege verification: inspect `has_table_privilege`, `has_column_privilege`, `has_function_privilege`, and `has_schema_privilege` for `PUBLIC`, `mmm_app`, `mmm_auth_app`, `mmm_operation_executor`, `mmm_auth_executor`, `mmm_history_writer`.
6. Current revision: `SELECT version_num FROM mmm.alembic_version;`.

---

## 9. Disposable Test Database Strategy (`DBADR-012` / `TPO-02`)

- **Hard rule:** **Never** run destructive, migration, privilege, or concurrency tests against `make_my_marriage_dev`.
- Fixture uses **separate** interactive admin variables (`MMM_TEST_ADMIN_HOST`, `MMM_TEST_ADMIN_PORT` [explicitly `5434`; rejects missing/`5432`/`5433`], `MMM_TEST_ADMIN_USER`, `MMM_TEST_ADMIN_PASSWORD`) plus `MMM_TEST_MIGRATOR_PASSWORD`, `MMM_TEST_APP_PASSWORD`, and `MMM_TEST_AUTH_APP_PASSWORD` — **no admin password embedded in a URL string**. Creates `make_my_marriage_test_<run_id>`, stamps `COMMENT ON DATABASE ... IS 'mmm_test_run:<run_id>'`, verifies empty `pg_auth_members`, runs `alembic upgrade 0002_foundation_workspace_wedding_family`, reverse-revokes & independently verifies temporary grants even on partial `GRANT`/migration failure, verifies `<run_id>` tag + `db_name != 'make_my_marriage_dev'` before `DROP DATABASE`, and cleans up even if `CREATE DATABASE` succeeded before `COMMENT`.
- Two-session race tests open two **independent** PostgreSQL connections against the same disposable DB (`READ COMMITTED`).
- **Required Phase 2 specification tests in disposable DB:** verify `uq_family_memberships_active_period` allows rejoin under a new `workspace_membership_id` while retaining old `ACTIVE` family membership untouched and inaccessible (`DFR-15` `ENDED`); verify `SUSPENDED` leaves linked family membership `ACTIVE` with access denied until `restore_workspace_membership` (`DFR-16`); verify zero `WORKSPACE_MEMBERSHIP_ENDED` events; verify zero `end_family_membership` `EXECUTE` / direct DML path for `mmm_app`; verify concurrent access-check vs `end_workspace_membership`/`suspend_workspace_membership` serialization; verify competing `BRIDE`/`GROOM` insert/status race (test-only privileged path, `DFR-03` deferred); verify `users.email_verified_at` `CHECK` across all 5 account states (full list in `Physical-Database-Design-v1.0.md §11`).

---

## 10. Backup & Recovery Considerations

- **Local dev (synthetic data):** Reproducible from Alembic migrations + seed script; optional `pg_dump -Fc` snapshot before risky experiments.
- **Controlled real-data pilot (`M5b`) & public production (Phase 11):** Automated encrypted `pg_dump` / managed backups, off-machine copy, **tested restore drill** into a disposable DB before `M5b` opens, and documented RPO/RTO (`DB Design v0.5 §23.1` proposes RPO 24h / RTO 8h — still unconfirmed, `DFR-13`).
- Backup restores must **not** silently reintroduce deleted personal data (`PRD v1.2 §27.7`).
