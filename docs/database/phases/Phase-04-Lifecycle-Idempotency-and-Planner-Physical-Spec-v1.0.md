# Phase 4 Physical Database Specification v1.0 — Lifecycle, Idempotency & Planner (`0004_lifecycle_idempotency_planner`)

**Prepared:** 2026-12-29  
**Status:** **PROPOSED — NOT APPROVED FOR IMPLEMENTATION.**  
**Revision:** `0004_lifecycle_idempotency_planner` · **Depends on:** `0003_authz_core`.  
**Pending Decisions:** `ARCH-DEC-02` (Planner tables in Ph4), `ARCH-DEC-03` (`idempotency_records` in Ph4).

---

## 1. Tables, Columns, Keys, Constraints & Indexes (8 Tables)

### 1.1 `mmm.idempotency_records` *(replaces Redis/in-memory keys — `ARCH-DEC-03`)*
| Column | Type | Null | Constraint / Notes |
|---|---|---|---|
| `id` | `UUID` | NO | `PK` |
| `scope_key` | `VARCHAR(160)` | NO | e.g. `ws_create:{user_id}` or `wedding:{wedding_id}:op` |
| `workspace_id` | `UUID` | YES | `FK → mmm.workspaces(id)` *(NULL only for `POST /workspaces`)* |
| `wedding_id` | `UUID` | YES | `FK (workspace_id, wedding_id) → mmm.weddings(workspace_id, id)` when non-null |
| `actor_user_id` | `UUID` | NO | `FK → mmm.users(id)` |
| `idempotency_key` | `VARCHAR(150)` | NO | Client header value |
| `request_hash` | `BYTEA` | NO | `CHECK (octet_length(request_hash) = 32)` (SHA-256 of canonical request) |
| `status` | `VARCHAR(20)` | NO | `CHECK (IN ('IN_PROGRESS','COMPLETED','FAILED'))` |
| `response_status` | `INTEGER` | YES | HTTP code |
| `response_reference` | `UUID` | YES | Created entity ID |
| `expires_at` | `TIMESTAMPTZ` | NO | `clock_timestamp() + interval '24 hours'` |
| `created_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` |
- **Unique:** `uq_idemp_scope_key (scope_key, idempotency_key)`. Same key + different `request_hash` → `409 IDEMPOTENCY_KEY_REUSED`.

### 1.2 `mmm.workspace_invitations` *(fills missing `MembershipInvitation` from `SDD §8.4` / `API v1.0 §5.2`)*
- `id PK`, `workspace_id UUID NOT NULL FK → workspaces(id)`, `invited_email_normalized VARCHAR(320) NOT NULL`, `invited_user_id UUID NULL FK → users(id)`, `token_hash BYTEA NOT NULL UNIQUE CHECK (octet_length = 32)` *(Python `secrets` + SHA-256 — `UDR-002`)*, `status VARCHAR(20) CHECK (IN ('PENDING','ACCEPTED','DECLINED','EXPIRED','REVOKED'))`, `invited_by_user_id UUID NOT NULL FK → users(id)`, `expires_at TIMESTAMPTZ NOT NULL`, `accepted_membership_id UUID NULL` (`FK (workspace_id, accepted_membership_id) → workspace_memberships(workspace_id, id)`), `responded_at TIMESTAMPTZ NULL`, `created_at TIMESTAMPTZ NOT NULL`.
- **Partial unique:** `uq_ws_inv_pending (workspace_id, invited_email_normalized) WHERE status = 'PENDING'`.
- **Rule:** Accepting creates `workspace_memberships (status='ACTIVE')` atomically — never bypasses email verification (`CFM-12`).

### 1.3 `mmm.wedding_status_history` *(covers `PRD §9.2–9.5` lifecycle & reschedule impact)*
- `id PK`, `workspace_id UUID NOT NULL`, `wedding_id UUID NOT NULL` (`FK (workspace_id, wedding_id) → weddings(workspace_id, id)`), `event_type VARCHAR(30) CHECK (IN ('CREATED','STATUS_CHANGED','DATE_CHANGED','RESCHEDULE_REVIEW_FLAGGED','ARCHIVED','REOPENED','CANCELLED'))`, `previous_status VARCHAR(20) NULL`, `new_status VARCHAR(20) NOT NULL`, `previous_date DATE NULL`, `new_date DATE NULL`, `actor_user_id UUID NOT NULL FK → users(id)`, `reason TEXT NULL`, `occurred_at TIMESTAMPTZ NOT NULL`.
- **Rule:** Date changes emit `RESCHEDULE_REVIEW_FLAGGED` (never silently assume vendor/venue/guest availability — `PRD §9.3`). Cancellation never marks refunds received (`PRD §9.4`).

### 1.4 `mmm.access_reviews` & 1.5 `mmm.access_review_items` *(no polymorphic FK!)*
- `access_reviews`: `id PK`, `workspace_id`, `wedding_id` (`FK → weddings(ws,id)`), `review_type VARCHAR(40)`, `review_status VARCHAR(20) CHECK (IN ('OPEN','COMPLETED','CANCELLED'))`, `reviewed_by_user_id FK → users(id)`, `started_at`, `completed_at`, `created_at`.
- `access_review_items`: `id PK`, `workspace_id`, `wedding_id`, `access_review_id FK → access_reviews(id)`, **typed nullable FKs** (`wedding_role_assignment_id`, `scoped_role_assignment_id`, `family_membership_id`), `CHECK (num_nonnulls(...) = 1)`, composite FKs ensuring same wedding, `review_result CHECK (IN ('RETAIN','REVOKE','MODIFY','INVESTIGATE'))`, `review_reason TEXT NULL`, `reviewed_at TIMESTAMPTZ NULL`. **SoD:** reviewer cannot solely mark `RETAIN` on their own privileged assignment.

### 1.6 `mmm.planner_organisations` *(MVP `PRD §25` — `ARCH-DEC-02`)*
- `id PK`, `display_name VARCHAR(180) NOT NULL CHECK (btrim(display_name) <> '')`, `business_email VARCHAR(320) NULL`, `logo_media_asset_id UUID NULL` *(FK added in Ph5 `0005`)*, `status VARCHAR(20) DEFAULT 'ACTIVE' CHECK (IN ('ACTIVE','SUSPENDED','ARCHIVED'))`, `created_by_user_id FK → users(id)`, `created_at`, `updated_at`.

### 1.7 `mmm.planner_team_members`
- `id PK`, `planner_org_id FK → planner_organisations(id)`, `user_id FK → users(id)`, `team_role VARCHAR(30) CHECK (IN ('LEAD_PLANNER','TEAM_MEMBER'))`, `status VARCHAR(20) CHECK (IN ('ACTIVE','SUSPENDED','ENDED'))`, `joined_at`, `ended_at`, `created_at`.
- **Partial unique:** `uq_ptm_open (planner_org_id, user_id) WHERE status IN ('ACTIVE','SUSPENDED')`.

### 1.8 `mmm.planner_assignments` *(wedding-scoped — client owns all wedding data!)*
- `id PK`, `planner_org_id FK → planner_organisations(id)`, `workspace_id UUID NOT NULL`, `wedding_id UUID NOT NULL` (`FK (workspace_id, wedding_id) → weddings(workspace_id, id)`), `status VARCHAR(20) CHECK (IN ('ACTIVE','SUSPENDED','REVOKED','COMPLETED'))`, `assigned_by_user_id FK → users(id)`, `revoked_by_user_id UUID NULL FK → users(id)`, `starts_at`, `revoked_at`, `created_at`.
- **Candidate key:** `UNIQUE (wedding_id, id)` *(target for `role_assignment_scopes.planner_assignment_id` in `0004` via `ALTER TABLE`!)*.
- **Partial unique:** `uq_pa_active (planner_org_id, wedding_id) WHERE status IN ('ACTIVE','SUSPENDED')`.
- **Exit invariant (`PRD §25.7`):** Revoking a `planner_assignments` row atomically revokes planner team scoped access for **that wedding only** without touching any wedding/guest/finance/family records.

---

## 2. Alterations to Prior Tables
- Add `planner_assignment_id UUID NULL` + `FK (wedding_id, planner_assignment_id) → mmm.planner_assignments(wedding_id, id)` + expand `scope_type` & `num_nonnulls(...) = 1` CHECK on `mmm.role_assignment_scopes` (`0003`).
- Optional (if approved): add `reason TEXT NULL` to `mmm.operation_contexts` so history triggers persist caller `p_reason` instead of `NULL`.

## 3. Permissions, History & Functions
- `WORKSPACE_OWNER` only for `workspace_invitations` create/revoke, `wedding` archive/reopen/cancel, and `planner_assignments` grant/revoke (`UDR-012 #11`).
- Protected history written to `wedding_status_history` & `audit_events` (`mmm_history_writer`).
- RPCs (`mmm_operation_executor` → `mmm_app`): `create_workspace_invitation`, `accept_workspace_invitation`, `transition_wedding_status`, `reschedule_wedding_date`, `create_planner_org`, `manage_planner_team_member`, `assign_planner_to_wedding`, `revoke_planner_assignment`.

## 4. Test Matrix (Phase 4)
1. `Idempotency-Key` replay returns stored response; same key + different payload returns `409`.
2. Two concurrent `accept_workspace_invitation` calls → exact 1 `ACTIVE` membership, 1 failure.
3. Unverified user cannot accept or create workspace (`CFM-12`).
4. Reactivating `ARCHIVED` wedding without 1+1 active `BRIDE`/`GROOM` fails (`UDR-008b`).
5. Planner assigned to Wedding A gets `404` on Wedding B (`PRD §25.7`); revoking planner removes team access while leaving all client data intact.
6. Access-review self-retain blocked; cross-wedding assignment in `access_review_items` rejected by composite FK.
7. Date change logs `RESCHEDULE_REVIEW_FLAGGED` in `wedding_status_history`.
