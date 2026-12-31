# Phase 3 Physical Database Specification v1.0 — AuthZ Core & Audit (`0003_authz_core`)

**Prepared:** 2026-12-29  
**Status:** **PROPOSED — NOT APPROVED FOR IMPLEMENTATION.** *(Evolves Phase 3 Draft v0.2 with full PRD/ERD/HLD/API traceability.)*  
**Revision:** `0003_authz_core` · **Depends on:** `0001_foundation_identity_auth`, `0002_foundation_workspace_wedding_family`.  
**Open Decisions Blocking Approval:** `ARCH-DEC-06` (audit separation & `COUPLE_ADMIN` matrix), `ARCH-DEC-07` (typed scopes vs `wedding_resources`), `add_family_membership` scoped `COUPLE_ADMIN` extension (`UDR-012 #7`), `WEDDING_GUEST` seed question.

> All tables live in schema `mmm`, owned by `mmm_schema_owner`, PK default `gen_random_uuid()`, UTC `TIMESTAMPTZ`, `VARCHAR + CHECK`, `ON DELETE RESTRICT`. Zero direct DML for `mmm_app`, `mmm_auth_app`, or `PUBLIC`.

---

## 1. Tables, Columns, Keys, Constraints & Indexes (11 Tables)

### 1.1 `mmm.roles` *(seed catalog — 10 roles)*
| Column | Type | Null | Constraint / Notes |
|---|---|---|---|
| `id` | `UUID` | NO | `PK` |
| `code` | `VARCHAR(60)` | NO | `UNIQUE` (`WORKSPACE_OWNER`, `COUPLE_ADMIN`, `FAMILY_ORGANISER`, `FAMILY_FINANCIAL_APPROVER`, `PROFESSIONAL_PLANNER`, `PLANNER_TEAM_MEMBER`, `FAMILY_VIEWER`, `EVENT_LEAD`, `CHECKIN_STAFF`, `WEDDING_GUEST` *[pending confirmation]*) |
| `name` | `VARCHAR(100)` | NO | `CHECK (btrim(name) <> '')` |
| `scope_type` | `VARCHAR(30)` | NO | `CHECK (IN ('WORKSPACE','WEDDING','FAMILY','FINANCE_SCOPE','PLANNER_PROJECT','EVENT','GUEST'))` |
| `is_system_role` | `BOOLEAN` | NO | `DEFAULT TRUE` |
| `status` | `VARCHAR(20)` | NO | `DEFAULT 'ACTIVE' CHECK (IN ('ACTIVE','DEPRECATED'))` |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` |

### 1.2 `mmm.permissions` *(4-gate activation separates seed from live enablement!)*
| Column | Type | Null | Constraint / Notes |
|---|---|---|---|
| `id` | `UUID` | NO | `PK` |
| `code` | `VARCHAR(150)` | NO | `UNIQUE`; `CHECK (code ~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$')` *(strict 3-seg canonical rule!)* |
| `module` | `VARCHAR(60)` | NO | First segment |
| `resource` | `VARCHAR(60)` | NO | Second segment |
| `action` | `VARCHAR(60)` | NO | Third segment |
| `description` | `TEXT` | YES | — |
| `catalogue_status` | `VARCHAR(20)` | NO | `CHECK (IN ('DRAFT','APPROVED','DEPRECATED'))` *(Gate 1: catalogue existence)* |
| `is_operation_implemented` | `BOOLEAN` | NO | `DEFAULT FALSE` *(Gate 3: must be `FALSE` until handler exists)* |
| `release_enabled` | `BOOLEAN` | NO | `DEFAULT FALSE` *(Gate 4: explicit release flag)* |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` |

- **Activation invariant:** Permission evaluation **denies** unless `catalogue_status = 'APPROVED' AND is_operation_implemented = TRUE AND release_enabled = TRUE` **AND** active grant (`Gate 2`) exists. Seeding future codes never accidentally enables unimplemented operations.

### 1.3 `mmm.role_permission_grants`
| Column | Type | Null | Constraint / Notes |
|---|---|---|---|
| `id` | `UUID` | NO | `PK` |
| `role_id` | `UUID` | NO | `FK → mmm.roles(id) ON DELETE RESTRICT` |
| `permission_id` | `UUID` | NO | `FK → mmm.permissions(id) ON DELETE RESTRICT` |
| `effect` | `VARCHAR(10)` | NO | `CHECK (effect IN ('ALLOW','DENY'))` *(explicit `DENY` overrides `ALLOW`)* |
| `scope_requirement` | `VARCHAR(30)` | NO | `CHECK (IN ('NONE','WORKSPACE','WEDDING','FAMILY','FINANCE_SCOPE','PLANNER_PROJECT','EVENT','TASK','ASSIGNED_ONLY'))` |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` |
- **Unique:** `uq_role_perm_grant (role_id, permission_id)`.

### 1.4 `mmm.wedding_role_assignments`
| Column | Type | Null | Constraint / Notes |
|---|---|---|---|
| `id` | `UUID` | NO | `PK` |
| `workspace_id` | `UUID` | NO | Immutable tenant root |
| `wedding_id` | `UUID` | NO | Immutable; `FK (workspace_id, wedding_id) → mmm.weddings(workspace_id, id)` |
| `workspace_membership_id` | `UUID` | NO | Immutable exact period; `FK (workspace_id, workspace_membership_id, user_id) → mmm.workspace_memberships(workspace_id, id, user_id)` *(inherits `DFR-15`/`16`!)* |
| `user_id` | `UUID` | NO | Immutable assignee |
| `role_id` | `UUID` | NO | `FK → mmm.roles(id)` |
| `assignment_status` | `VARCHAR(20)` | NO | `CHECK (IN ('ACTIVE','SUSPENDED','REVOKED','EXPIRED'))` *(`REVOKED` terminal — reassignment creates new row)* |
| `starts_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` |
| `expires_at` | `TIMESTAMPTZ` | YES | `CHECK (expires_at IS NULL OR expires_at > starts_at)` |
| `assigned_by_user_id` | `UUID` | NO | `FK → mmm.users(id)` |
| `revoked_by_user_id` | `UUID` | YES | `FK → mmm.users(id)` |
| `revoked_at` | `TIMESTAMPTZ` | YES | Paired CHECK with `assignment_status = 'REVOKED'` |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` |
- **Candidate key:** `UNIQUE (wedding_id, id)`.
- **Partial unique:** `uq_wra_active_period (wedding_id, workspace_membership_id, role_id) WHERE assignment_status IN ('ACTIVE','SUSPENDED')`.
- **Index:** `ix_wra_lookup (wedding_id, user_id, assignment_status)`.

### 1.5 `mmm.scoped_role_assignments`
- Same structure & FKs as `wedding_role_assignments`, plus candidate key `uq_sra_wedding_id (wedding_id, id)` and `UNIQUE (workspace_id, wedding_id, id)` for child scope binding.
- Multiple roles/periods permitted; revocation is **terminal** (re-grant creates a new row with fresh `starts_at`).

### 1.6 `mmm.role_assignment_scopes` *(typed composite FKs — `ARCH-DEC-07` Option A; retires `wedding_resources`!)*
| Column | Type | Null | Constraint / Notes |
|---|---|---|---|
| `id` | `UUID` | NO | `PK` |
| `workspace_id` | `UUID` | NO | Immutable |
| `wedding_id` | `UUID` | NO | Immutable; **fixes `PDD v0.3` missing `wedding_id`!** |
| `assignment_id` | `UUID` | NO | `FK (workspace_id, wedding_id, assignment_id) → mmm.scoped_role_assignments(workspace_id, wedding_id, id)` |
| `family_id` | `UUID` | YES | `FK (wedding_id, family_id) → mmm.families(wedding_id, id)` *(Phase 3 target)* |
| `scope_type` | `VARCHAR(30)` | NO | `CHECK (scope_type IN ('FAMILY'))` *(extended in Ph4/5/8/10 as typed cols are added: `planner_assignment_id`, `event_id`, `task_id`, `media_collection_id`)* |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` |
- **Invariant CHECK:** `CHECK (num_nonnulls(family_id) = 1)` (updated as future typed cols arrive).
- **Partial unique:** `uq_ras_family (assignment_id, family_id) WHERE family_id IS NOT NULL`.

### 1.7 `mmm.role_assignment_delegations` & 1.8 `mmm.delegation_permissions`
- `role_assignment_delegations`: `id PK`, `workspace_id`, `wedding_id` (`FK → weddings(ws,id)`), `source_wedding_assignment_id UUID NULL`, `source_scoped_assignment_id UUID NULL` *(fixes `PDD v0.3` ambiguous `source_assignment_id`!)*, `CHECK (num_nonnulls(...) = 1)`, composite FKs to `(wedding_id, id)` on both source tables, `delegated_to_user_id FK → users(id)`, `delegation_status CHECK (IN ('PENDING','ACTIVE','REVOKED','EXPIRED'))`, `starts_at`, `expires_at` (`> starts_at`), `approved_by_user_id FK → users(id)`, `CHECK (approved_by_user_id <> delegated_to_user_id)` *(no self-approval)*, `reason TEXT NULL`, `revoked_at`, `created_at`.
- `delegation_permissions`: `(delegation_id, permission_id) PK`, FKs to `role_assignment_delegations(id)` & `permissions(id)`, `created_at`.

### 1.9 `mmm.audit_events` *(protected append-only business/permission/export audit)*
| Column | Type | Null | Constraint / Notes |
|---|---|---|---|
| `id` | `UUID` | NO | `PK` |
| `workspace_id` | `UUID` | YES | `FK → mmm.workspaces(id)` |
| `wedding_id` | `UUID` | YES | `FK (workspace_id, wedding_id) → mmm.weddings(workspace_id, id)` when non-null |
| `family_id` | `UUID` | YES | `FK (wedding_id, family_id) → mmm.families(wedding_id, id)` when non-null |
| `actor_user_id` | `UUID` | YES | `FK → mmm.users(id)` |
| `actor_guest_id` | `UUID` | YES | Typed FK added in Ph6a (no polymorphic ID!) |
| `event_type` | `VARCHAR(100)` | NO | Controlled code (incl. `PERMISSION_*`, `ROLE_*`, `EXPORT_*`) |
| `visibility_scope` | `VARCHAR(30)` | NO | `CHECK (IN ('WORKSPACE','WEDDING_SHARED','FAMILY_SCOPED','PRIVATE_FINANCE','PRIVATE_GUEST','SECURITY_SENSITIVE','MEDICAL_INCIDENT'))` *(drives `COUPLE_ADMIN` deny-by-default filter!)* |
| `resource_type` | `VARCHAR(40)` | NO | Label |
| `resource_id` | `UUID` | NO | Snapshot ID (append-only historical log — intentionally no FK so historical rows survive future purges) |
| `before_snapshot` | `JSONB` | YES | Server-redacted only (zero tokens/hashes/passwords/raw PII) |
| `after_snapshot` | `JSONB` | YES | Server-redacted only |
| `reason` | `TEXT` | YES | — |
| `correlation_id` | `UUID` | YES | `X-Request-ID` |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` |
- **Indexes:** `ix_audit_wedding_time (wedding_id, created_at DESC)`, `ix_audit_ws_time (workspace_id, created_at DESC)`.

### 1.10 `mmm.access_decision_audit` *(append-only authz `ALLOW`/`DENY` + sensitive reads — replaces `sensitive_access_events`)*
- `id PK`, `workspace_id UUID NULL`, `wedding_id UUID NULL`, `actor_user_id UUID NULL FK → users(id)`, `action VARCHAR(150) NOT NULL`, `resource_type VARCHAR(40) NULL`, `resource_id UUID NULL`, `decision VARCHAR(10) CHECK (IN ('ALLOW','DENY'))`, `is_sensitive_read BOOLEAN NOT NULL DEFAULT FALSE`, `reason_code VARCHAR(80) NULL`, `correlation_id UUID NULL`, `created_at TIMESTAMPTZ NOT NULL`.
- **Index:** `ix_ada_wedding_time (wedding_id, created_at DESC)`.

### 1.11 `mmm.authentication_events` *(append-only security log written by `mmm_auth_executor` — `DB v0.5 §6.1`)*
- `id PK`, `user_id UUID NULL FK → users(id)`, `event_type VARCHAR(50) CHECK (IN ('REGISTER','LOGIN_OK','LOGIN_FAIL','LOGOUT','LOGOUT_ALL','EMAIL_VERIFY','PW_RESET_REQ','PW_RESET_OK','SESSION_REVOKE'))`, `outcome VARCHAR(20) CHECK (IN ('SUCCESS','FAILURE','BLOCKED'))`, `ip_hmac BYTEA NULL CHECK (ip_hmac IS NULL OR octet_length(ip_hmac) = 32)`, `correlation_id UUID NULL`, `created_at TIMESTAMPTZ NOT NULL`. **Zero** raw emails, tokens, cookies, passwords, or digests!

---

## 2. Deny-by-Default `COUPLE_ADMIN` Audit Visibility Matrix (`ARCH-DEC-06`, proposed)

| `visibility_scope` | `WORKSPACE_OWNER` | Scoped `COUPLE_ADMIN` | `FAMILY_ORGANISER` | Others |
|---|---|---|---|---|
| `WORKSPACE` | Allow (redacted) | **Deny** | Deny | Deny |
| `WEDDING_SHARED` | Allow (redacted) | Allow (assigned wedding, redacted) | Deny (`UDR-012 #8`) | Deny |
| `FAMILY_SCOPED` | Metadata only | Allow **only** if explicitly scoped to `family_id` | Deny | Deny |
| `PRIVATE_FINANCE` / `PRIVATE_GUEST` | **Deny** | **Deny** | Deny | Deny |
| `SECURITY_SENSITIVE` / `MEDICAL_INCIDENT` | **Deny** (explicit grant/break-glass) | **Deny** | Deny | Deny |

---

## 3. Permissions, Trust Boundary, `SECURITY DEFINER` Functions & Concurrency

- **Writers:** `mmm_history_writer` (`INSERT` only on `audit_events` & `access_decision_audit` via `operation_contexts`); `mmm_auth_executor` (`INSERT` only on `authentication_events`). Zero `UPDATE`/`DELETE` on audit tables!
- **Functions (`mmm_operation_executor` → `EXECUTE` to `mmm_app`):** `assign_wedding_role`, `revoke_wedding_role`, `assign_scoped_role`, `revoke_scoped_role`, `create_delegation`, `revoke_delegation`, `evaluate_permission(session_digest, wedding_id, perm_code, family_id?)`, `list_redacted_audit_events(session_digest, wedding_id, ...)`.
- **`add_family_membership` restriction:** Kept **`WORKSPACE_OWNER`-only** unless you explicitly approve the Phase 3 scoped `COUPLE_ADMIN` extension (`UDR-012 #7`).
- **Concurrency:** Global lock order (`users → session → workspace → wedding → membership/assignment`); post-wait fresh read; revocation is terminal (`REVOKED → ACTIVE` blocked).
- **Downgrade guard:** Refuse `downgrade()` if `wedding_role_assignments`, `scoped_role_assignments`, or `audit_events` contain rows unless explicit disposable-DB test flag is set.

## 4. Test Matrix (Phase 3)
1. 4-gate activation proof (seeded unimplemented perm denied even with `ALLOW` grant).
2. Explicit `DENY` overrides `ALLOW`; `DFR-15`/`16` (`ENDED`/`SUSPENDED` `wm`) disables role assignment immediately.
3. Cross-wedding scope insert rejected by composite FK `(workspace_id, wedding_id, assignment_id)`.
4. Dual-role concurrent grant/revoke race & terminal revocation check.
5. Audit forgery denial (`mmm_app` direct `INSERT`/`UPDATE`/`DELETE` on all 3 audit tables blocked; `COUPLE_ADMIN` sees zero `PRIVATE_FINANCE`/`PRIVATE_GUEST`/`WORKSPACE` rows).
6. Redaction proof (zero raw tokens/digests/passwords in `authentication_events` / `audit_events`).
7. Downgrade data-presence guard test.
