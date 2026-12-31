# Physical Database Design v1.0 — Foundation Specification

**Prepared:** 2026-12-27  
**Status:** Specification draft ready for database implementation review (**not executed DDL**; no database, role, schema, table, function, or migration has been created).  
**Supersedes:** `Physical-Database-Design-v0.4.md` through `v0.9.md` (and supersedes `Make My Marriage — Physical Database Design.pdf` v0.3 for the foundation slice).  
**Scope:** **Phase 2–4 Foundation Slice ONLY** — identity, sessions, challenges, workspaces, workspace memberships/ownership, weddings, wedding settings, families, family memberships, protected history, `operation_contexts`, and minimal RBAC/ABAC foundation table references. Future feature tables (events, tasks, guests, households, RSVP, finance, vendors, catering, website, media, comms, check-in, incidents, AI) are **explicitly out of scope** here and listed in §12 so nothing is designed prematurely.  
**Target:** PostgreSQL `18.7` · Native Windows · Port `5434` · No Docker · Alembic sole migration authority · ₹0 additional dev spend · Synthetic data only during local development.

---

## 1. Fixes Applied From `PDD v0.9`

Every internal defect caught during the Phase 0 audit is fixed in this v1.0 specification:

| # | Defect in `PDD v0.9` | Fixed in `v1.0` |
|---|---|---|
| 1 | `PENDING` vs `PENDING_EMAIL` contradiction (`§6.1` vs `§7`) | Single canonical enum: `PENDING_EMAIL`, `ACTIVE`, `SUSPENDED`, `LOCKED`, `DEACTIVATED` (`UDR-005` approved) |
| 2 | `user_sessions.credential_version` granted in `§9.2` but absent from `§7` | Explicitly added `credential_version INTEGER NOT NULL` snapshot column on `user_sessions` alongside `users.credential_version` |
| 3 | Invalid column-level `DELETE(context_id,...)` grant syntax in `§9.2` | Corrected to **table-level `DELETE`** on `operation_contexts` (row-scoped inside `close_operation_context`) |
| 4 | Caller-supplied `expires_at` / `expiry_policy` regression vs `v0.8` | Removed caller-supplied expiry from `issue_*` and `create_user_session`; **DB enforces fixed bounds using `clock_timestamp()`** |
| 5 | `issue_email_verification_challenge` email-return / delivery hand-off gap | **Least-privilege hand-off defined:** `register_pending_user_with_verification`, `issue_email_verification_challenge`, and `issue_password_reset_challenge` return **only `(should_send: BOOLEAN)`** (no `user_id`, email, hash, or token returned; **zero** `users` `SELECT` granted to `mmm_auth_app`). Auth service sends raw 43-char token **in memory only** post-commit to the submitted matching email and discards it (never in DB, outbox table, logs, or JSON). |
| 6 | Undefined digest encoding (`BYTEA` vs hex `TEXT`) | Single canonical format: `secrets.token_bytes(32)` → 43-char `base64url` transport → **`BYTEA` 32-byte `sha256(raw_bytes)`** with `CHECK (octet_length(col) = 32)` (`UDR-002`) |
| 7 | `request_digest` (v0.7) vs `request_fingerprint` (v0.9) drift | Standardized as `request_fingerprint BYTEA` (nullable, 32-byte correlation digest when present) |
| 8 | Duplicate transaction-trace sections (`§8` & `§10`) | Consolidated into one authoritative §8 transaction contract |
| 9 | Idle-refresh lock wording drift | Standardized: `validate_session_for_operation` acquires `FOR UPDATE` on `user_sessions` when refreshing `last_seen_at`/`idle_expires_at`, otherwise `FOR SHARE`; always locks `users` `FOR SHARE` first |
| 10 | Grantor shift on temporary schema `CREATE` | Standardized: **bootstrap administrator** grants & revokes temporary `SET ROLE` memberships and temporary schema `CREATE` during migration windows (never permanent grants) |
| 11 | Dropped `PDB-001`–`PDB-021` ledger | Full decision traceability preserved in `Unresolved-Decisions-and-Approval-Register-v1.0.md` |

---

## 2. PostgreSQL 18.7 Architecture & Conventions

- **Engine & version:** PostgreSQL `18.7` (native Windows service `postgresql-x64-18`, port `5434`). Existing PostgreSQL 14 and 19 installations remain untouched.
- **Database name:** `make_my_marriage_dev` (local dev only; **never** used for destructive/concurrency tests). Disposable test databases use `make_my_marriage_test_<run_id>`.
- **Primary keys:** Globally unique `UUID` generated server-side via PostgreSQL built-in **`gen_random_uuid()`** (`DEFAULT gen_random_uuid()` — zero extensions, no `uuid-ossp`).
  - **Technical rationale:** Foundation inserts happen inside PostgreSQL `SECURITY DEFINER` functions (`mmm_auth_executor` / `mmm_operation_executor`). Server-side `gen_random_uuid()` keeps function signatures minimal, prevents caller-chosen UUID spoofing/collisions, and works uniformly for SQL functions, Alembic seeds, and ORM inserts. Python `uuid.uuid4()` is reserved for HTTP correlation headers (`X-Request-ID`, `Idempotency-Key`), not DB primary keys.
- **Timestamps:** `TIMESTAMPTZ` in UTC only. All expiry and lifecycle time comparisons inside functions use **`clock_timestamp()`** (not `now()`/`transaction_timestamp()`) so waits across row locks cannot bypass expiry.
- **Enums / statuses:** `VARCHAR` + explicit `CHECK (...)` constraints (avoid native PostgreSQL `ENUM` types so future migrations remain clean and reversible).
- **Flexible data:** Avoid `JSONB` for core relationships or tenancy keys.
- **Extensions:** **Zero required extensions.** `pgcrypto` is **not** required (`UDR-002` approved Python `secrets` + SHA-256).

---

## 3. Seven-Role Database Security Model & Schema Ownership

*Status: `UDR-001` approved with implementation proof obligations (`TPO-01`, `TPO-03`).*

> **Critical boundary note:** The seven-role model provides **database credential and privilege separation** — **NOT** OS process isolation. `UDR-003` (holding `mmm_app` and `mmm_auth_app` in one FastAPI process) is **approved for local synthetic-data development ONLY**; real-data pilot (`M5b`) and public production remain **UNRESOLVED**.

| Role | Type | Ownership | Callable / Access Surface | Explicit Prohibitions |
|---|---|---|---|---|
| `mmm_schema_owner` | `NOLOGIN` | Owns application schema (`mmm`), all tables, indexes, constraints, ordinary views/types | Effective DDL role during reviewed Alembic windows (`SET ROLE mmm_schema_owner`) | Never used at runtime; no login |
| `mmm_migrator` | `LOGIN` | None permanently | Dedicated Alembic login; temporarily granted `SET TRUE, INHERIT FALSE, ADMIN FALSE` membership in `mmm_schema_owner` during migration windows only | Zero business DML; no runtime use; no permanent owner membership |
| `mmm_app` | `LOGIN` | None | Business runtime login; `CONNECT` on DB, `USAGE` on `mmm`, **`EXECUTE` only** on approved named business functions | **No** direct table DML; **no** auth functions; **no** `operation_contexts`; **no** history access; **no** `SET ROLE`; **no** `actor_user_id` input |
| `mmm_auth_app` | `LOGIN` | None | Auth runtime login; `CONNECT` on DB, `USAGE` on `mmm`, **`EXECUTE` only** on named auth/session functions | **No** direct table DML; **no** business functions; **no** `validate_session_for_operation`; **no** `SET ROLE`; **no** schema `CREATE` |
| `mmm_operation_executor` | `NOLOGIN` | Owns named business `SECURITY DEFINER` functions + `open_operation_context` / `close_operation_context` / `read_current_operation_context` | Exact column-level grants on business tables + `operation_contexts`; **`EXECUTE` only** on `validate_session_for_operation` | **No** `users.password_hash`, `normalized_email`, challenge tables, or `user_sessions`; **no** history DML; **no** schema `CREATE` |
| `mmm_auth_executor` | `NOLOGIN` | Owns named auth/session `SECURITY DEFINER` functions + private `validate_session_for_operation` | Exact column-level grants on `users`, `user_sessions`, `email_verification_challenges`, `password_reset_challenges` | **No** business tables, history tables, or `operation_contexts`; **no** schema `CREATE` |
| `mmm_history_writer` | `NOLOGIN` | Owns trigger-invoked history & deferred invariant validation functions | Exact `INSERT` on protected history tables; minimal `SELECT` on validation columns; **`EXECUTE` only** on `read_current_operation_context` | **No** runtime `EXECUTE`; **no** auth tables; **no** business `UPDATE`/`DELETE`; **no** permanent schema `CREATE` |

### Schema Boundary
- Dedicated application schema: **`mmm`** (owned by `mmm_schema_owner`). Do **not** place application objects in `public`.
- `PUBLIC` revoked: `CONNECT`, `TEMPORARY`, `CREATE` on database; `CREATE`, `USAGE` on `public` and `mmm`; `EXECUTE` on all functions.
- `alembic_version` lives in `mmm` (owned by `mmm_schema_owner`; readable/writable only via `mmm_migrator` acting as `mmm_schema_owner`).
- Every `SECURITY DEFINER` function explicitly sets: `SET search_path = pg_catalog, mmm, pg_temp` and schema-qualifies all `mmm.*` object references.

---

## 4. Logical Table Inventory (Foundation Slice — 15 Tables)

*All tables live in schema `mmm`. Future feature tables are deferred (see §12).*

### 4.1 Identity, Auth & Sessions (4 Tables)

#### 1. `mmm.users`
| Column | Type | Null | Default / Constraint | Notes |
|---|---|---|---|---|
| `id` | `UUID` | NO | `PK` | Globally unique user ID |
| `display_name` | `VARCHAR(150)` | NO | `CHECK (btrim(display_name) <> '')` | User display name |
| `email` | `VARCHAR(320)` | NO | — | Original display email |
| `normalized_email` | `VARCHAR(320)` | NO | `CHECK (normalized_email = lower(btrim(normalized_email)))` | Lowercased/trimmed lookup key |
| `password_hash` | `TEXT` | NO | `CHECK (length(password_hash) > 0)` | Argon2id PHC string (never plaintext) |
| `account_status` | `VARCHAR(20)` | NO | `DEFAULT 'PENDING_EMAIL' CHECK (account_status IN ('PENDING_EMAIL','ACTIVE','SUSPENDED','LOCKED','DEACTIVATED'))` | `UDR-005` approved 5-state enum |
| `email_verified_at` | `TIMESTAMPTZ` | YES | `CHECK ((account_status = 'PENDING_EMAIL' AND email_verified_at IS NULL) OR (account_status IN ('ACTIVE','SUSPENDED','LOCKED','DEACTIVATED') AND email_verified_at IS NOT NULL))` | Strictly `NULL` iff `PENDING_EMAIL`; **required non-null for every other state** |
| `credential_version` | `INTEGER` | NO | `DEFAULT 1 CHECK (credential_version >= 1)` | Incremented atomically on password reset & exit from `ACTIVE` |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC |
| `updated_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC |

- **Indexes / Unique:** Partial unique index `uq_users_active_normalized_email` on `(normalized_email)` `WHERE account_status <> 'DEACTIVATED'` (allows future email reuse policy only if approved; prevents duplicate live accounts).
- **Note:** `LOCKED` threshold/unlock and `SUSPENDED`/`DEACTIVATED` admin workflows are deferred (`DFR-06`, `DFR-07`) — states exist in `CHECK` now so schema does not need breaking changes later.
- **Unverified account lifecycle consistency:** Registration inserts `PENDING_EMAIL` with `email_verified_at = NULL`. Email verification (`complete_email_verification`) atomically transitions `PENDING_EMAIL → ACTIVE` and sets `email_verified_at = clock_timestamp()`. Transitions to `SUSPENDED`, `LOCKED`, or `DEACTIVATED` preserve the existing non-null `email_verified_at`. `lookup_login_credential`, `create_user_session`, and `validate_session_for_operation` all require `account_status = 'ACTIVE' AND email_verified_at IS NOT NULL`. Because every non-`PENDING_EMAIL` state requires non-null `email_verified_at`, an unverified `PENDING_EMAIL` row cannot transition directly to `DEACTIVATED` — future unverified-account cleanup/erasure (`DFR-06`) must either delete/purge the row or explicitly revisit this constraint.

#### 2. `mmm.user_sessions`
*(Web cookie-only MVP per `UDR-006`; `user_refresh_tokens` & `device_name` deferred to Phase 12.)*

| Column | Type | Null | Default / Constraint | Notes |
|---|---|---|---|---|
| `id` | `UUID` | NO | `PK` | Session identifier (safe for `/auth/sessions` display, **never** token) |
| `user_id` | `UUID` | NO | `FK → mmm.users(id) ON DELETE RESTRICT` | Owning account |
| `secret_hash` | `BYTEA` | NO | `UNIQUE`, `CHECK (octet_length(secret_hash) = 32)` | SHA-256 of raw 32-byte token (`UDR-002`) |
| `credential_version` | `INTEGER` | NO | `CHECK (credential_version >= 1)` | Snapshot of `users.credential_version` at creation (fixes `v0.9` gap) |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC |
| `last_seen_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | Updated on authenticated activity |
| `idle_expires_at` | `TIMESTAMPTZ` | NO | `CHECK (idle_expires_at <= absolute_expires_at)` | DB-fixed default: `created_at + interval '12 hours'` |
| `absolute_expires_at` | `TIMESTAMPTZ` | NO | `CHECK (absolute_expires_at > created_at)` | DB-fixed default: `created_at + interval '7 days'` |
| `revoked_at` | `TIMESTAMPTZ` | YES | — | Set on logout, rotation, reset, or exit from `ACTIVE` |

- **Indexes:** `ix_user_sessions_user_live` on `(user_id, absolute_expires_at)` `WHERE revoked_at IS NULL`.
- **Invariant:** Reactivation of a user **never** clears `revoked_at` or decrements `credential_version` (`UDR-005`).

#### 3. `mmm.email_verification_challenges`
| Column | Type | Null | Default / Constraint | Notes |
|---|---|---|---|---|
| `id` | `UUID` | NO | `PK` | Challenge ID |
| `user_id` | `UUID` | NO | `FK → mmm.users(id) ON DELETE RESTRICT` | Target account |
| `token_hash` | `BYTEA` | NO | `UNIQUE`, `CHECK (octet_length(token_hash) = 32)` | SHA-256 of raw 32-byte token (`UDR-002`) |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC |
| `expires_at` | `TIMESTAMPTZ` | NO | `CHECK (expires_at > created_at)` | DB-fixed default: `created_at + interval '24 hours'` |
| `consumed_at` | `TIMESTAMPTZ` | YES | — | Single-use marker |
| `revoked_at` | `TIMESTAMPTZ` | YES | — | Set when superseded by resend |

- **Check:** `NOT (consumed_at IS NOT NULL AND revoked_at IS NOT NULL)`.
- **Indexes:** `ix_email_verif_user_live` on `(user_id, expires_at)` `WHERE consumed_at IS NULL AND revoked_at IS NULL`.

#### 4. `mmm.password_reset_challenges`
- Identical structure/constraints to `email_verification_challenges`, with DB-fixed default `expires_at = created_at + interval '30 minutes'`.
- **Check:** `NOT (consumed_at IS NOT NULL AND revoked_at IS NOT NULL)`.
- **Indexes:** `ix_pw_reset_user_live` on `(user_id, expires_at)` `WHERE consumed_at IS NULL AND revoked_at IS NULL`.

---

### 4.2 Workspaces, Ownership & Memberships (4 Tables)

#### 5. `mmm.workspaces`
| Column | Type | Null | Default / Constraint | Notes |
|---|---|---|---|---|
| `id` | `UUID` | NO | `PK` | Workspace ID (tenant root; multiple weddings allowed, `CFM-05`) |
| `display_name` | `VARCHAR(150)` | NO | `CHECK (btrim(display_name) <> '')` | Workspace name |
| `lifecycle_status` | `VARCHAR(20)` | NO | `DEFAULT 'ACTIVE' CHECK (lifecycle_status IN ('ACTIVE','INACTIVE'))` | Inactive allowed `NULL` owner pointer (`UDR-008a`) |
| `current_owner_membership_id` | `UUID` | YES | Nullable **only** in-tx when `ACTIVE`, or when `INACTIVE` (`CFM-06`, `UDR-008a`) | Points to active membership period; **no duplicate `owner_user_id`** |
| `created_by_user_id` | `UUID` | NO | `FK → mmm.users(id) ON DELETE RESTRICT` | Creator snapshot (immutable) |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC (immutable) |
| `updated_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC |

- **Deferred composite FK (added after `workspace_memberships` exists):**  
  `fk_workspaces_current_owner`: `(id, current_owner_membership_id) → mmm.workspace_memberships(workspace_id, id) DEFERRABLE INITIALLY DEFERRED ON DELETE RESTRICT`.
  - Proves referenced membership exists **in the same workspace** (`id` = `workspace_id`).
- **Deferred constraint trigger:** `trg_check_workspace_owner` validates at `COMMIT` that if `lifecycle_status = 'ACTIVE'`, `current_owner_membership_id IS NOT NULL` AND referenced membership has `status = 'ACTIVE'` (`CFM-06`, `UDR-008a`).

#### 6. `mmm.workspace_memberships`
| Column | Type | Null | Default / Constraint | Notes |
|---|---|---|---|---|
| `id` | `UUID` | NO | `PK` | Immutable membership-period ID |
| `workspace_id` | `UUID` | NO | `FK → mmm.workspaces(id) ON DELETE RESTRICT` | Immutable |
| `user_id` | `UUID` | NO | `FK → mmm.users(id) ON DELETE RESTRICT` | Immutable |
| `status` | `VARCHAR(20)` | NO | `CHECK (status IN ('ACTIVE','SUSPENDED','ENDED'))` | `CFM-09` |
| `joined_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | Immutable |
| `suspended_at` | `TIMESTAMPTZ` | YES | — | Paired CHECK below |
| `ended_at` | `TIMESTAMPTZ` | YES | — | Paired CHECK below |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC |

- **State/timestamp CHECK:**
  - `ACTIVE`: `suspended_at IS NULL AND ended_at IS NULL`
  - `SUSPENDED`: `suspended_at IS NOT NULL AND ended_at IS NULL`
  - `ENDED`: `suspended_at IS NULL AND ended_at IS NOT NULL`
- **Candidate keys (exact arity):**
  - `uq_ws_memberships_ws_id`: `UNIQUE (workspace_id, id)` — target for `workspaces.current_owner_membership_id` FK.
  - `uq_ws_memberships_ws_id_user`: `UNIQUE (workspace_id, id, user_id)` — target for `workspace_ownership_history` & `family_memberships` FKs.
- **Open-period partial unique index (`CFM-09` confirmed):**
  - `uq_ws_memberships_open_period`: `UNIQUE (workspace_id, user_id) WHERE status IN ('ACTIVE', 'SUSPENDED')`.
  - Prevents duplicate active/suspended periods; allows rejoin after `ENDED` as a **new row**.
- **Immutability & transition trigger:** `id`, `workspace_id`, `user_id`, `joined_at` immutable. `ENDED → any` rejected. `ACTIVE → SUSPENDED` and `ACTIVE → ENDED` **rejected** if parent workspace is `ACTIVE` and `current_owner_membership_id = OLD.id` (`CFM-07`).

#### 7. `mmm.workspace_ownership_history` *(protected append-only)*
| Column | Type | Null | Default / Constraint | Notes |
|---|---|---|---|---|
| `id` | `UUID` | NO | `PK` | Event ID |
| `workspace_id` | `UUID` | NO | `FK → mmm.workspaces(id) ON DELETE RESTRICT` | Tenant |
| `event_type` | `VARCHAR(30)` | NO | `CHECK (event_type IN ('INITIAL_ASSIGNMENT','TRANSFER'))` | `TRANSFER` unused until `DFR-01` approved |
| `previous_membership_id` | `UUID` | YES | Composite FK below | NULL iff `INITIAL_ASSIGNMENT` |
| `previous_owner_user_id` | `UUID` | YES | Composite FK below | NULL iff `INITIAL_ASSIGNMENT` |
| `new_membership_id` | `UUID` | NO | Composite FK below | — |
| `new_owner_user_id` | `UUID` | NO | Composite FK below | — |
| `actor_user_id` | `UUID` | NO | `FK → mmm.users(id) ON DELETE RESTRICT` | From `operation_contexts` |
| `reason` | `TEXT` | YES | — | Optional audit reason |
| `occurred_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC |

- **Composite FKs:** `(workspace_id, previous_membership_id, previous_owner_user_id)` and `(workspace_id, new_membership_id, new_owner_user_id)` → `mmm.workspace_memberships(workspace_id, id, user_id)`.
- **Tuple consistency CHECK:** `INITIAL_ASSIGNMENT` requires both `previous_*` NULL; `TRANSFER` requires both NOT NULL.

#### 8. `mmm.workspace_membership_events` *(protected append-only)*
- Columns: `id UUID PK`, `workspace_id UUID NOT NULL`, `membership_id UUID NOT NULL`, `user_id UUID NOT NULL`, `event_type VARCHAR(30) NOT NULL CHECK (IN ('CREATED','SUSPENDED','RESTORED','ENDED'))`, `actor_user_id UUID NOT NULL FK → users(id)`, `reason TEXT NULL`, `occurred_at TIMESTAMPTZ NOT NULL`.
- Composite FK: `(workspace_id, membership_id, user_id) → mmm.workspace_memberships(workspace_id, id, user_id) ON DELETE RESTRICT`.

---

### 4.3 Weddings & Families (6 Tables)

#### 9. `mmm.weddings`
| Column | Type | Null | Default / Constraint | Notes |
|---|---|---|---|---|
| `id` | `UUID` | NO | `PK` | Wedding ID |
| `workspace_id` | `UUID` | NO | `FK → mmm.workspaces(id) ON DELETE RESTRICT` | Immutable parent workspace |
| `display_name` | `VARCHAR(200)` | NO | `CHECK (btrim(display_name) <> '')` | Wedding title |
| `bride_display_name` | `VARCHAR(150)` | YES | — | Optional at creation |
| `groom_display_name` | `VARCHAR(150)` | YES | — | Optional at creation |
| `wedding_date` | `DATE` | YES | — | Local wedding date |
| `timezone` | `VARCHAR(64)` | NO | `CHECK (btrim(timezone) <> '')` | IANA timezone (e.g. `Asia/Kolkata`) |
| `lifecycle_status` | `VARCHAR(20)` | NO | `DEFAULT 'ACTIVE' CHECK (lifecycle_status IN ('DRAFT','PLANNING','ACTIVE','COMPLETED','CANCELLED','ARCHIVED'))` | Reconciled w/ `PRD v1.2 §9.1` |
| `created_by_user_id` | `UUID` | NO | `FK → mmm.users(id) ON DELETE RESTRICT` | Creator snapshot |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC |
| `updated_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC |

- **Candidate key:** `uq_weddings_workspace_id`: `UNIQUE (workspace_id, id)` — target for tenant-safe child FKs.
- **Index:** `ix_weddings_ws_status` on `(workspace_id, lifecycle_status)`.
- **Deferred invariant trigger (`CFM-10`, `UDR-008b`):** Whenever `lifecycle_status = 'ACTIVE'` (including creation and reactivation from `ARCHIVED`), `COMMIT` requires exact 1 `ACTIVE` `BRIDE` and exact 1 `ACTIVE` `GROOM` row in `mmm.families`. Archiving **never** modifies or deletes families.

#### 10. `mmm.wedding_settings`
- Columns: `id UUID PK`, `wedding_id UUID NOT NULL UNIQUE FK → mmm.weddings(id) ON DELETE RESTRICT`, `default_language VARCHAR(20) NOT NULL DEFAULT 'en'`, `timezone VARCHAR(64) NOT NULL`, `guest_access_enabled BOOLEAN NOT NULL DEFAULT FALSE`, `created_at TIMESTAMPTZ NOT NULL`, `updated_at TIMESTAMPTZ NOT NULL`.
- Created atomically with wedding.

#### 11. `mmm.families`
| Column | Type | Null | Default / Constraint | Notes |
|---|---|---|---|---|
| `id` | `UUID` | NO | `PK` | Family ID |
| `wedding_id` | `UUID` | NO | `FK → mmm.weddings(id) ON DELETE RESTRICT` | Immutable |
| `family_type` | `VARCHAR(20)` | NO | `CHECK (family_type IN ('BRIDE','GROOM'))` | Immutable |
| `display_name` | `VARCHAR(150)` | NO | `CHECK (btrim(display_name) <> '')` | e.g., Bride's Family / Groom's Family |
| `lifecycle_status` | `VARCHAR(20)` | NO | `DEFAULT 'ACTIVE' CHECK (lifecycle_status IN ('ACTIVE','INACTIVE'))` | Deactivation workflow **deferred (`DFR-03`)** |
| `created_by_user_id` | `UUID` | NO | `FK → mmm.users(id) ON DELETE RESTRICT` | Creator snapshot |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC |
| `updated_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC |

- **Candidate key:** `uq_families_wedding_id`: `UNIQUE (wedding_id, id)`.
- **Partial unique index:** `uq_families_active_type`: `UNIQUE (wedding_id, family_type) WHERE lifecycle_status = 'ACTIVE'` (immediate "at most one" check; deferred trigger enforces "exact one" for `ACTIVE` weddings).

#### 12. `mmm.family_memberships`
| Column | Type | Null | Default / Constraint | Notes |
|---|---|---|---|---|
| `id` | `UUID` | NO | `PK` | Period ID |
| `workspace_id` | `UUID` | NO | Immutable | Links exact workspace (`CFM-11`) |
| `workspace_membership_id` | `UUID` | NO | Immutable | Exact workspace-membership period (`CFM-11`) |
| `user_id` | `UUID` | NO | Immutable | Must match workspace membership user |
| `wedding_id` | `UUID` | NO | Immutable | Must match workspace |
| `family_id` | `UUID` | NO | Immutable | Must match wedding |
| `status` | `VARCHAR(20)` | NO | `CHECK (status IN ('ACTIVE','ENDED'))` | Family membership period (`ENDED` terminal) |
| `joined_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | Immutable |
| `ended_at` | `TIMESTAMPTZ` | YES | `CHECK ((status = 'ACTIVE' AND ended_at IS NULL) OR (status = 'ENDED' AND ended_at IS NOT NULL))` | — |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC |

- **Composite FKs (3 — proves exact tenant, exact user, exact period):**
  1. `(workspace_id, workspace_membership_id, user_id) → mmm.workspace_memberships(workspace_id, id, user_id) ON DELETE RESTRICT`
  2. `(workspace_id, wedding_id) → mmm.weddings(workspace_id, id) ON DELETE RESTRICT`
  3. `(wedding_id, family_id) → mmm.families(wedding_id, id) ON DELETE RESTRICT`
- **Partial unique index (replaces broken `UNIQUE (wedding_id, family_id, user_id) WHERE status = 'ACTIVE'`):**
  - `uq_family_memberships_active_period`: **`UNIQUE (family_id, workspace_membership_id) WHERE status = 'ACTIVE'`**
  - **Rationale:** Under **approved `DFR-15` Option C (2026-12-28)**, an old `ACTIVE` family membership remains `ACTIVE` after its referenced workspace membership becomes `ENDED`. The previous index on `(wedding_id, family_id, user_id)` would falsely block rejoining the same family under a new workspace-membership period. Including `wedding_id` or `workspace_id` in this index is **redundant** because composite FKs + PKs already guarantee functional dependency: `family_id → wedding_id` (via `families.id` PK) and `workspace_membership_id → (workspace_id, user_id)` (via `workspace_memberships.id` PK). Combined with `CFM-09` (`UNIQUE (workspace_id, user_id) WHERE status IN ('ACTIVE','SUSPENDED')`), at most **one open** workspace-membership period can exist per `(workspace_id, user_id)`, so at most **one *effectively active*** family membership can exist per `(family_id, user_id)` at any time — while allowing a new row for a new period on rejoin and preserving the old row untouched.
- **Lifecycle rule (`CFM-11` + approved `DFR-15` Option C + approved `DFR-16`, 2026-12-28):**
  - **Confirmed (`CFM-11`):** `family_memberships` must reference the exact same-user `workspace_membership_id` period (enforced by composite FK above).
  - **Approved (`DFR-15` Option C — `ENDED` workspace memberships ONLY, 2026-12-28):** When a non-owner workspace membership becomes `ENDED`, linked `family_memberships` rows **remain `ACTIVE`** unchanged — **no automatic transition to `ENDED`** and **no automatic `WORKSPACE_MEMBERSHIP_ENDED` event**. Effective access remains denied because `wm.status <> 'ACTIVE'`.
  - **Approved (`DFR-16` — `SUSPENDED` workspace memberships, 2026-12-28):** When a non-owner workspace membership becomes `SUSPENDED`, linked `family_memberships` rows **remain `ACTIVE`** unchanged — **no row modification** and **no termination event**. Effective access is denied while `wm.status <> 'ACTIVE'`. Restoring the workspace membership (`SUSPENDED → ACTIVE`) restores effective access eligibility (subject to active family/wedding/workspace state) with **no** new family membership automatically created.
  - **Rejoining (after `ENDED`):** Creates a **new** `workspace_memberships` row (`wm2`) and requires a **separately authorized** new `family_memberships` row referencing `wm2`. Old workspace/family rows (`wm1` and its `family_memberships` row) are **never** reactivated, modified, or reused.
  - **Deferred:** Direct family-membership termination (`POST /weddings/{wd}/family-memberships/{fmid}/end`) remains deferred pending explicit permission decision (`UDR-012 #7` approved adding members only). **No runtime function or `EXECUTE` grant exists for it.**

#### 13. `mmm.family_membership_events` *(protected append-only)*
- Columns: `id UUID PK`, `workspace_id UUID NOT NULL`, `family_membership_id UUID NOT NULL` (`fk_family_member_events_fm → mmm.family_memberships(id) ON DELETE RESTRICT`; concise name respects PostgreSQL's 63-byte identifier limit), `user_id UUID NOT NULL`, `event_type VARCHAR(20) NOT NULL CHECK (IN ('CREATED','ENDED'))`, `cause VARCHAR(40) NOT NULL CHECK (IN ('DIRECT_ADD','DIRECT_END'))`, `actor_user_id UUID NOT NULL FK → mmm.users(id)`, `reason TEXT NULL`, `occurred_at TIMESTAMPTZ NOT NULL`. *(No `WORKSPACE_MEMBERSHIP_ENDED` event under approved `DFR-15` Option C; `'DIRECT_END'` is **reserved only** — zero runtime write path while direct termination is deferred.)*

#### 14. `mmm.family_lifecycle_history` *(protected append-only)*
- Columns: `id UUID PK`, `wedding_id UUID NOT NULL`, `family_id UUID NOT NULL`, `event_type VARCHAR(30) NOT NULL CHECK (IN ('CREATED','DEACTIVATED','REACTIVATED'))`, `actor_user_id UUID NOT NULL FK → mmm.users(id)`, `reason TEXT NULL`, `occurred_at TIMESTAMPTZ NOT NULL`. Composite FK: `(wedding_id, family_id) → mmm.families(wedding_id, id)`.

*(Note: Core RBAC tables — `roles`, `permissions`, `role_permission_grants`, `wedding_role_assignments`, `scoped_role_assignments`, `access_decision_audit`, `audit_events` — belong to the **Phase 3 AuthZ revision** immediately following Phase 2 bootstrap proof, keeping Revision `001` minimal and testable. See §12.)*

---

### 4.4 Operation Context Table (1 Table)

#### 15. `mmm.operation_contexts`
| Column | Type | Null | Default / Constraint | Notes |
|---|---|---|---|---|
| `context_id` | `UUID` | NO | `PK` | Context instance ID |
| `transaction_id` | `XID8` | NO | `pg_current_xact_id()` | Current PostgreSQL 18 64-bit xid |
| `backend_pid` | `INTEGER` | NO | `pg_backend_pid()` | Current backend session |
| `actor_user_id` | `UUID` | NO | `FK → mmm.users(id) ON DELETE RESTRICT` | Derived from validated session digest only |
| `operation_code` | `VARCHAR(80)` | NO | — | Controlled by business function |
| `workspace_id` | `UUID` | NO | — | Target workspace (**required for all foundation business ops**). Inside `create_workspace_with_owner`, pre-allocate `v_workspace_id := gen_random_uuid()`, open context with `v_workspace_id`, then insert `workspaces(id = v_workspace_id)`. **No FK** on this ephemeral tx-local table (deleted before `COMMIT`; history triggers compare `ctx.workspace_id = NEW.workspace_id` directly). Future non-workspace platform ops would require a reviewed migration. |
| `target_type` | `VARCHAR(40)` | NO | — | Controlled target entity label |
| `target_id` | `UUID` | NO | — | Target row ID |
| `request_fingerprint` | `BYTEA` | YES | `CHECK (request_fingerprint IS NULL OR octet_length(request_fingerprint) = 32)` | Optional correlation hash (unified name fixing `v0.7`/`v0.9` drift) |
| `opened_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` | UTC |

- **Unique:** `uq_op_ctx_tx_pid`: `UNIQUE (transaction_id, backend_pid)` — enforces **at most one open context per transaction**.
- **Grants:** `mmm_operation_executor` gets `SELECT`, `INSERT`, **table-level `DELETE`** (no `UPDATE`). `mmm_history_writer`, `mmm_app`, `mmm_auth_app`, and `PUBLIC` get **zero** direct table privileges.
- **Deferred cleanup check:** `CONSTRAINT TRIGGER` (`enforce_operation_context_closed()`, owned by `mmm_operation_executor` because `mmm_history_writer` holds zero direct `operation_contexts` access per §5.1) rejects `COMMIT` if any row for `(pg_current_xact_id(), pg_backend_pid())` remains open.
- **Reason persistence note:** `operation_contexts` intentionally has no `reason` column in v1.0. Although `suspend_workspace_membership`, `restore_workspace_membership`, and `end_workspace_membership` accept `p_reason TEXT DEFAULT NULL` and history tables define `reason TEXT NULL`, row triggers currently insert `reason = NULL`. Persisting `reason` requires an explicitly approved schema revision adding `reason TEXT NULL` to `operation_contexts` (not invented in `0002`).

---

## 5. Exact Column- & Function-Level Privilege Matrix

### 5.1 Direct Table Privileges (`mmm_app`, `mmm_auth_app`, `PUBLIC` = NONE)

| Table | `mmm_auth_executor` | `mmm_operation_executor` | `mmm_history_writer` |
|---|---|---|---|
| `users` | `SELECT(id,email,normalized_email,password_hash,account_status,email_verified_at,credential_version)`; `INSERT(id,display_name,email,normalized_email,password_hash,account_status,credential_version,created_at,updated_at)`; `UPDATE(password_hash,account_status,email_verified_at,credential_version,updated_at)` | `SELECT(id,account_status,email_verified_at)` *(target-user validation only; no email/hash)* | `SELECT(id,account_status,email_verified_at)` |
| `user_sessions` | `SELECT(id,user_id,secret_hash,credential_version,created_at,last_seen_at,idle_expires_at,absolute_expires_at,revoked_at)`; `INSERT(...)`; `UPDATE(last_seen_at,idle_expires_at,revoked_at)` | None *(calls private validator)* | None |
| `email_verification_challenges` | `SELECT(id,user_id,token_hash,expires_at,consumed_at,revoked_at)`; `INSERT(...)`; `UPDATE(consumed_at,revoked_at)` | None | None |
| `password_reset_challenges` | `SELECT(id,user_id,token_hash,expires_at,consumed_at,revoked_at)`; `INSERT(...)`; `UPDATE(consumed_at,revoked_at)` | None | None |
| `workspaces` | None | `SELECT(id,lifecycle_status,current_owner_membership_id)`; `INSERT(...)`; `UPDATE(current_owner_membership_id,display_name,updated_at)` | `SELECT(id,lifecycle_status,current_owner_membership_id)` |
| `workspace_memberships` | None | `SELECT(id,workspace_id,user_id,status)`; `INSERT(...)`; `UPDATE(status,suspended_at,ended_at)` | `SELECT(id,workspace_id,user_id,status)` |
| `weddings` | None | `SELECT(id,workspace_id,lifecycle_status)`; `INSERT(...)`; `UPDATE(display_name,bride_display_name,groom_display_name,wedding_date,timezone,updated_at)` | `SELECT(id,workspace_id,lifecycle_status)` |
| `wedding_settings` | None | `SELECT/INSERT/UPDATE` | None |
| `families` | None | `SELECT(id,wedding_id,family_type,lifecycle_status)`; `INSERT(...)` *(no deactivate/delete until `DFR-03`)* | `SELECT(id,wedding_id,family_type,lifecycle_status)` |
| `family_memberships` | None | `SELECT(id,workspace_id,workspace_membership_id,user_id,wedding_id,family_id,status)`; `INSERT(...)`; `UPDATE(status,ended_at)` | `SELECT(id,workspace_id,workspace_membership_id,user_id,wedding_id,family_id,status)` |
| 4 history tables | None | None | `INSERT` only *(no `SELECT`/`UPDATE`/`DELETE`)* |
| `operation_contexts` | None | `SELECT`, `INSERT`, **table-level `DELETE`** | None *(uses `read_current_operation_context`)* |

*(No `DELETE` privilege on any business or history table.)*

### 5.2 `SECURITY DEFINER` Function Ownership & `EXECUTE` ACL

All functions set `SECURITY DEFINER`, `SET search_path = pg_catalog, mmm, pg_temp`, and `REVOKE ALL ON FUNCTION ... FROM PUBLIC`.

| Function(s) | Owner | `EXECUTE` Granted To | Notes |
|---|---|---|---|
| `register_pending_user_with_verification`, `lookup_login_credential`, `issue_email_verification_challenge`, `complete_email_verification`, `create_user_session`, `resolve_user_session`, `list_user_sessions`, `revoke_user_session(BYTEA)`, `revoke_user_session(BYTEA, UUID)`, `revoke_all_user_sessions`, `rotate_user_session`, `issue_password_reset_challenge`, `complete_password_reset` | `mmm_auth_executor` | `mmm_auth_app` only | Fixed DB expiry bounds; `register_*` / `issue_*` return **only `(should_send: BOOLEAN)`** (no `user_id`/email/token/hash returned; zero `users` `SELECT` for `mmm_auth_app`). Challenge resend cooldown checks DB-fixed `expires_at` (`23h 59m` / `29m`) to avoid adding an unapproved `SELECT(created_at)` grant. `revoke_user_session` is overloaded: `(BYTEA)` for `/auth/logout` and `(BYTEA, UUID)` for `DELETE /auth/sessions/{id}` (own sessions only, `UDR-012 #10`). Never return `secret_hash`; generic failure on unknown/expired/replayed tokens |
| `validate_session_for_operation(p_session_digest BYTEA, p_refresh_idle BOOLEAN DEFAULT FALSE)` | `mmm_auth_executor` | `mmm_operation_executor` only | Locks `users` `FOR SHARE`, then `user_sessions` (`FOR UPDATE` when `p_refresh_idle = TRUE`, else `FOR SHARE`); checks `ACTIVE`, verified, `revoked_at IS NULL`, `idle_expires_at > clock_timestamp()`, `absolute_expires_at > clock_timestamp()`, `user_sessions.credential_version = users.credential_version`; returns `(derived_user_id, account_status, email_verified_at, session_id)` |
| `create_workspace_with_owner`, `create_wedding_with_families`, `suspend_workspace_membership`, `restore_workspace_membership`, `end_workspace_membership`, `add_family_membership` | `mmm_operation_executor` | `mmm_app` only | Accept `p_session_digest BYTEA` + typed target args; **zero** `actor_user_id` params. In Phase 2 (`0002`), `add_family_membership` fails closed to active `WORKSPACE_OWNER` only until Phase 3 (`0003`) introduces scoped `COUPLE_ADMIN` assignment tables (`UDR-012 #7`). **Excluded (deferred — NO function or `EXECUTE` grant):** `ownership-transfer` (`CFM-08`), `deactivate_family` (`DFR-03`), **`end_family_membership`** (`UDR-012 #7` approved adding only). |
| `open_operation_context`, `close_operation_context`, `enforce_operation_context_closed`, `has_effective_family_access(UUID, UUID, UUID)` | `mmm_operation_executor` | Owner / trigger internal only | Zero runtime `EXECUTE`. `has_effective_family_access` enforces the `DFR-15`/`DFR-16` predicate under `FOR SHARE` locks without expanding the 6-function `mmm_app` surface. |
| `read_current_operation_context` | `mmm_operation_executor` | `mmm_history_writer` only | Returns context tuple for `(pg_current_xact_id(), pg_backend_pid())` or raises |
| History & deferred validation trigger functions *(except `enforce_operation_context_closed` above)* | `mmm_history_writer` | Temporary `EXECUTE` to migration owner during `CREATE TRIGGER` only | Zero runtime `EXECUTE` |

---

## 6. Critical Invariants & Deferred Triggers

1. **Active workspace owner (`CFM-06`, `UDR-008a`):** Deferred composite FK + deferred trigger guarantee every committed `ACTIVE` workspace has `current_owner_membership_id NOT NULL` pointing to an `ACTIVE` membership in that same workspace. `INACTIVE` workspaces may hold `NULL`; reactivation must assign an `ACTIVE` owner in the same transaction.
2. **Active owner protection (`CFM-07`):** Immediate `BEFORE UPDATE` trigger blocks `ACTIVE → SUSPENDED` or `ACTIVE → ENDED` while the parent workspace is `ACTIVE` and points to that membership.
3. **Open membership period (`CFM-09`):** Partial unique index on `(workspace_id, user_id) WHERE status IN ('ACTIVE','SUSPENDED')`; `ENDED` is terminal (`BEFORE UPDATE` trigger rejects exiting `ENDED`); identity columns immutable.
4. **Active wedding `BRIDE`/`GROOM` families (`CFM-10`, `UDR-008b`):** Partial unique index prevents duplicates immediately; deferred trigger guarantees committed `ACTIVE` weddings have exact 1 `ACTIVE` `BRIDE` + 1 `ACTIVE` `GROOM`. `ARCHIVED` weddings sit outside this count check; reactivation restores 1+1 in the same transaction.
5. **Exact family-membership period & effective-access predicate (`CFM-11` + `DFR-15` Option C [`ENDED`] + `DFR-16` [`SUSPENDED`], both approved 2026-12-28):**
   - Triple composite FK `(workspace_id, workspace_membership_id, user_id)` + `(workspace_id, wedding_id)` + `(wedding_id, family_id)`.
   - **`DFR-15` Option C (`ENDED`):** Ending a non-owner workspace membership leaves linked `family_memberships` rows `ACTIVE` unchanged (**no** auto-`ENDED`, **no** `WORKSPACE_MEMBERSHIP_ENDED` event). Effective access is denied; rejoining creates new `wm2` + separately authorized `fm2`.
   - **`DFR-16` (`SUSPENDED`):** Suspending a non-owner workspace membership leaves linked `family_memberships` rows `ACTIVE` unchanged (**no** row modification, **no** termination event). Effective access is denied while `wm.status <> 'ACTIVE'`; restoring `wm` (`SUSPENDED → ACTIVE`) restores eligibility without creating a new family membership.
   - **Authoritative effective-access predicate** (must be enforced inside **both** database business functions and FastAPI's centralized access evaluator — **never** by frontend or API filtering alone):
     ```text
     fm.status = 'ACTIVE'
     AND wm.id = fm.workspace_membership_id
     AND wm.user_id = fm.user_id
     AND wm.workspace_id = fm.workspace_id
     AND wm.status = 'ACTIVE'
     AND f.id = fm.family_id
     AND f.wedding_id = fm.wedding_id
     AND f.lifecycle_status = 'ACTIVE'
     AND w.id = fm.wedding_id
     AND w.workspace_id = fm.workspace_id
     AND w.lifecycle_status = 'ACTIVE'
     AND ws.id = fm.workspace_id
     AND ws.lifecycle_status = 'ACTIVE'
     ```
     *(Under `READ COMMITTED`, functions checking family access lock `wm` `FOR SHARE` — or `FOR UPDATE` when suspending/terminating `wm` — and re-read after lock waits so a concurrent workspace-membership suspension or termination cannot race past an access check.)*
   - API denial behavior: when `wm.status = 'ENDED'` (`DFR-15`) or `wm.status = 'SUSPENDED'` (`DFR-16`), any family-scoped read/write using that membership is denied (`404` anti-enumeration for tenant/wedding/family reads; `403` when already authorized in workspace context without eligible active period — exact route codes per `Permission-Catalogue-v1.1.md §5`).
   - Direct family-membership termination remains deferred (`UDR-012 #7` approved adding members only; **no runtime `EXECUTE` grant or direct table DML path exists**).
6. **Account exit & reactivation (`UDR-005`):** Leaving `ACTIVE` revokes all open `user_sessions` and increments `users.credential_version` atomically. Reactivation **never** clears `revoked_at` or decrements `credential_version`.
7. **Context cleanup:** Deferred constraint trigger rejects `COMMIT` if any row in `operation_contexts` remains open for `(pg_current_xact_id(), pg_backend_pid())`.

---

## 7. Concurrency & Locking Protocol (`READ COMMITTED`)

Deferred triggers check final commit state; they do **not** serialize concurrent writers. Every mutating function operates under `READ COMMITTED` with a strict global lock order and **post-wait fresh reads** (separate SQL statements after acquiring a lock):

1. **Users** — ascending UUID order (`FOR SHARE` for ordinary session/business calls; `FOR UPDATE` for email verify, password reset, account exit).
2. **Session** — `FOR UPDATE` if refreshing `last_seen_at`/`idle_expires_at`, else `FOR SHARE`. Re-read digest, `revoked_at`, expiry against `clock_timestamp()`, and `credential_version`.
3. **Workspace** — ascending UUID order (`FOR UPDATE` for owner/membership mutations or wedding creation).
4. **Wedding** — ascending UUID order (`FOR UPDATE` for family/status mutations).
5. **Membership / Family / Challenge rows** — ascending primary key order (`FOR UPDATE`).

- **Retry policy (`TPO-02`):** Retry whole idempotent transactions only on SQLSTATE `40P01` (`deadlock_detected`) or `40001` (`serialization_failure`), max 3 attempts with bounded jitter. Never retry constraint, auth, or authz failures.

---

## 8. Single-Connection Operation-Context Transaction Contract

1. FastAPI decodes the 43-char `base64url` session cookie → verifies exact 32-byte length → computes `hashlib.sha256(raw_bytes).digest()` (`BYTEA`, 32 B).
2. SQLAlchemy checks out **one** connection and starts an explicit transaction (`BEGIN`; no autocommit, no pool switch, no nested top-level business calls).
3. Calls named business function (`mmm_app` pool) with `session_digest` + typed target args (**no** `actor_user_id`, **no** `SET LOCAL` GUC).
4. Function calls `validate_session_for_operation(session_digest)` → derives `actor_user_id` (locks + post-wait re-read + `clock_timestamp()` + `credential_version` check).
5. Function authorizes `actor_user_id`, acquires parent locks in §7 order, and re-reads state.
6. Function calls `open_operation_context(...)` **before** business DML.
7. Business DML executes → `mmm_history_writer` row triggers invoke `read_current_operation_context()`, validate `OLD`/`NEW` against context, and insert append-only history.
8. Function calls `close_operation_context(context_id)` (table-level `DELETE`). Deferred trigger verifies no leaked row.
9. `COMMIT` on success; any exception rolls back idle update, context, business rows, and history atomically.

---

## 9. Retention & Deletion Considerations

- Foundation uses **`ON DELETE RESTRICT`** on all critical FKs — zero cascading deletes on users, workspaces, memberships, weddings, families, or history.
- No legal retention periods are invented (`DFR-06` deferred to legal/DPDP review before public prod).
- Soft deletion is never treated as privacy erasure. Anonymisation and hard-delete dependency rules remain deferred until Phase 11.

---

## 10. Alembic Authority

- Alembic (`services/api/alembic/`) is the **sole** schema migration authority.
- All PostgreSQL-specific indexes, `CHECK` constraints, deferred FKs, triggers, `SECURITY DEFINER` functions, `search_path`, ownership transfers, and `GRANT`/`REVOKE` statements live in **explicit, reviewed Alembic revisions** (never autogenerate-only).
- Exact bootstrap vs. Alembic boundaries and temporary elevation runbook are specified in `docs/database/Database-Bootstrap-and-Migration-Specification-v1.0.md`.

---

## 11. Mandatory Testing & Proof Obligations (`M1`)

Before `M1` passes on a **disposable** PostgreSQL `18.7` database (`make_my_marriage_test_<run_id>`, never `make_my_marriage_dev`):
1. Empty-DB `alembic upgrade head` + catalog check of owners, `SECURITY DEFINER`, `search_path`, ACLs, `PUBLIC` revocations, and full temp-grant revocation.
2. Direct-SQL denials as `mmm_app` (auth functions, `users`, `user_sessions`, challenges, `operation_contexts`, history tables, `validate_session_for_operation`, `SET ROLE`).
3. Direct-SQL denials as `mmm_auth_app` (business functions, direct DML, `SET ROLE`).
4. Forged-actor tests (`SET LOCAL app.actor_user_id` ignored; malformed/wrong-length `BYTEA` rejected).
5. Replay & expiry tests (consumed verification/reset token, revoked/rotated session, expired session after lock wait, `credential_version` mismatch).
6. Two-session `READ COMMITTED` race tests: owner suspend/end vs update, competing `BRIDE`/`GROOM` insert/status update via test-only privileged path *(no runtime `deactivate_family` function — `DFR-03` deferred)*, password reset vs session create, duplicate token consume, concurrent logout vs business call.
7. Missing/leaked `operation_contexts` failure & mid-operation rollback atomicity.
8. Log/exception/SQL-echo redaction (zero raw tokens, cookies, or SHA-256 digests).
9. **Option C family-membership & rejoin lifecycle tests (`DFR-15` — `ENDED` only):**
   - Ending a non-owner workspace membership (`wm1`) leaves linked `family_memberships` row (`fm1`) **`ACTIVE`** and writes **zero** `WORKSPACE_MEMBERSHIP_ENDED` events.
   - Effective access check / DB business function **denies** access via `fm1` while `wm1.status = 'ENDED'`.
   - Rejoining the same workspace creates a **new** `workspace_memberships` row (`wm2`, distinct UUID) while `wm1` remains `ENDED`.
   - Adding the rejoined user to the same family creates a **new** `family_memberships` row (`fm2` referencing `wm2`) — succeeding under `uq_family_memberships_active_period`.
   - `fm1` remains untouched (`status = 'ACTIVE'`, still linked to `wm1`) and **inaccessible**; attempting a second `ACTIVE` row for `(family_id, wm2)` fails with unique violation (`23505`).
   - **Concurrent access vs. termination:** Session A checks effective family access (`FOR SHARE` on `wm1` / re-read after wait) while Session B executes `end_workspace_membership(wm1)` (`FOR UPDATE` on `wm1`) — deterministic serialization under `READ COMMITTED`; if Session B commits first, Session A re-reads `wm1.status = 'ENDED'` and denies access.
10. **Workspace suspension & restoration family-membership tests (`DFR-16` — `SUSPENDED`):**
    - Suspending a non-owner workspace membership (`wm`) leaves linked `family_memberships` row (`fm`) **`ACTIVE`** unchanged and writes **zero** family-membership termination events.
    - Effective access check / DB business function **denies** access via `fm` while `wm.status = 'SUSPENDED'`.
    - Restoring `wm` (`SUSPENDED → ACTIVE`) restores effective access eligibility via existing `fm` with **zero** new `family_memberships` rows created.
    - Concurrent access check (`FOR SHARE` on `wm`) vs `suspend_workspace_membership(wm)` (`FOR UPDATE` on `wm`) serializes deterministically under `READ COMMITTED`.
11. **Email verification timestamp `CHECK` across all 5 account states:**
    - `PENDING_EMAIL` + `email_verified_at IS NULL` → **succeeds**.
    - `PENDING_EMAIL` + `email_verified_at NOT NULL` → **rejected** (check violation `23514`).
    - Each of `ACTIVE`, `SUSPENDED`, `LOCKED`, `DEACTIVATED` + `email_verified_at IS NULL` → **rejected** (`23514`).
    - Each of `ACTIVE`, `SUSPENDED`, `LOCKED`, `DEACTIVATED` + `email_verified_at NOT NULL` → **succeeds**.
    - Direct transition `PENDING_EMAIL → DEACTIVATED` without setting `email_verified_at` → **rejected** (`23514`).
12. **Deferred direct family-membership termination denial test:**
    - Assert no `mmm.end_family_membership` `EXECUTE` grant exists for `mmm_app` or `mmm_auth_app` or `PUBLIC`.
    - Assert `mmm_app` cannot directly `UPDATE`/`DELETE` `mmm.family_memberships` or `SET ROLE mmm_operation_executor`.

---

## 12. Deferred Feature Tables (Explicitly Out of Scope for v1.0)

Designed only when their phase begins (each requiring its own composite-FK inventory before migration):
- **Phase 3 AuthZ:** `roles`, `permissions`, `role_permission_grants`, `wedding_role_assignments`, `scoped_role_assignments`, `access_decision_audit`, `audit_events`.
- **Phase 5 Planning:** `events`, `event_venues`, `event_versions`, `event_schedule_items`, `event_schedule_versions`, `tasks`, `task_assignments`, `task_status_history`.
- **Phase 6a/6b Guests & RSVP:** `households`, `guests`, `guest_contacts`, `guest_preferences`, `household_contact_delegations`, `guest_relationships`, `guest_access_links`, `guest_otp_challenges`, `guest_sessions`, `event_invitations`, `invitation_deliveries`, `rsvp_responses`, `rsvp_response_history`, `household_rsvp_submissions`, minimal `outbox_events`.
- **Phase 7–10 Add-ons:** Finance/approvals/contributions, vendors/catering, website/media, full comms/announcements/exports, QR check-in/offline/incidents.
- **Phase 12 Post-MVP:** `user_refresh_tokens` (mobile), ownership-transfer request tables (`DFR-01`), family deactivation policies (`DFR-03`), optional RLS (`DFR-05`).

---

## 13. Unresolved Risks Carried Forward

1. **`UDR-003` — `create_user_session` trust boundary (HIGH):** Approved for **local synthetic-data development ONLY**. PostgreSQL cannot independently verify Python's Argon2id password check; a stolen `mmm_auth_app` credential can mint arbitrary sessions for active, verified accounts. Real-data pilot (`M5b`) and public production remain **UNRESOLVED**.
2. **Bootstrap admin custody & PG 18.7 port `5434` data-dir verification:** Port `5434` must be confirmed during authorised Phase 2 bootstrap without modifying PostgreSQL 14 or 19.
3. **Unverified `PENDING_EMAIL` cleanup (`DFR-06`):** Strict `email_verified_at` CHECK forbids `PENDING_EMAIL → DEACTIVATED` with `NULL` timestamp; future erasure/cleanup of unverified pending accounts must delete/purge rows or explicitly revisit the constraint.
4. **Direct family-membership termination (`POST /weddings/{wd}/family-memberships/{fmid}/end`):** Deferred pending explicit permission decision (`UDR-012 #7` approved adding members only; **no runtime function or `EXECUTE` grant exists**). *(Both `DFR-15` Option C [`ENDED`] and `DFR-16` [`SUSPENDED`] are **APPROVED 2026-12-28**.)*
