# Make My Marriage — Architecture Decisions & Trade-offs Register v1.0

**Prepared:** 2026-12-29  
**Status:** **PENDING USER APPROVAL — NO DECISION BELOW IS SILENTLY APPROVED.**  
**Purpose:** Evaluates the 10 open cross-module architecture decisions surfaced by the Product-to-Database Traceability Review, with explicit options, trade-offs, security/cost impact, and reasoned recommendations tailored to a solo-developer modular monolith on native Windows PostgreSQL `18.7`.

*(Previously closed decisions `CFM-01`–`CFM-14`, `UDR-001`–`UDR-012` [excl. `UDR-003` pilot/prod], `DFR-15`, and `DFR-16` remain in [Unresolved-Decisions-and-Approval-Register-v1.0.md](file:///c:/Make_My_Marriage/make-my-marriage/docs/architecture/Unresolved-Decisions-and-Approval-Register-v1.0.md) and are NOT reopened here.)*

---

## Summary Table

| ID | Decision | Recommended Option | Phase Impact | Status |
|---|---|---|---|---|
| `ARCH-DEC-01` | Generic vs module-specific approvals | **Option C — Hybrid:** shared `approval_requests`/`approval_decisions` engine + typed FK link columns *(no polymorphic `resource_id`)* | Ph7, Ph9, Ph10 | **PENDING APPROVAL** |
| `ARCH-DEC-02` | Planner organisations, team members & assignments | **Option A — Include in Phase 4** (`planner_organisations`, `planner_team_members`, `planner_assignments`) | Ph4 (`0004`), Ph5+ | **PENDING APPROVAL** |
| `ARCH-DEC-03` | Placement of `idempotency_records` | **Option A — Pull forward to Phase 4 (`0004`)** | Ph4 (`0004`) | **PENDING APPROVAL** |
| `ARCH-DEC-04` | Central `media_assets` architecture | **Option A — Minimal `media_assets` in Phase 5 (`0005`), full media/gallery in Phase 8 (`0009`)** | Ph5, Ph7, Ph8, Ph10 | **PENDING APPROVAL** |
| `ARCH-DEC-05` | Reusable `venues` vs event-specific `event_venues` | **Option A — Wedding-scoped reusable `venues` table** referenced by `events.venue_id` | Ph5 (`0005`) | **PENDING APPROVAL** |
| `ARCH-DEC-06` | Audit table separation & scope enforcement | **Option B — Keep `audit_events` + `access_decision_audit` + `authentication_events`; retire `sensitive_access_events`; deny-by-default `COUPLE_ADMIN` matrix** | Ph3 (`0003`) | **PENDING APPROVAL** |
| `ARCH-DEC-07` | Workspace, wedding & family scope representation | **Option A — Typed nullable FK columns on `role_assignment_scopes` (`CHECK num_nonnulls = 1`); retire polymorphic `wedding_resources`** | Ph3 (`0003`) | **PENDING APPROVAL** |
| `ARCH-DEC-08` | Canonical notification delivery states | **Option A — 7-state DB enum separating provider-accepted from delivered and including `UNKNOWN`** | Ph6b (`0007`), Ph9 (`0010`) | **PENDING APPROVAL** |
| `ARCH-DEC-09` | Couple Admin offline RSVP vs summary-only conflict | **Option B — Deny private family guest offline RSVP to `COUPLE_ADMIN` unless explicitly granted family-level read/manage scope** | Ph6b (`0007`) | **PENDING APPROVAL** |
| `ARCH-DEC-10` | Support, disputes & restricted admin access | **Option B — Defer full support portal to Phase 11; add minimal `support_requests` + `emergency_access_grants` schema in `0012` (zero unrestricted browsing)** | Ph11 (`0012`) | **PENDING APPROVAL** |

---

## Detailed Trade-off Analysis

### `ARCH-DEC-01` — Generic vs Module-Specific Approval Architecture
- **Conflict:** `PDD v0.3 §§13.1–13.3` & `API v1.0 §14` define generic `approval_requirements` / `approval_requests` / `approval_decisions`, while `DB Design v0.5 §§10.1, 13.1` defines `expense_approvals` and `announcement_approvals`.
- **Option A — Fully generic polymorphic (`resource_type`, `resource_id`):** One engine, minimal tables, **but zero DB FK integrity** (dangling references possible, hard to enforce distinct family/expense rules cleanly).
- **Option B — Separate module tables (`expense_approvals`, `announcement_approvals`, `walk_in_approvals`, `family_transfer_approvals`):** Strongest FKs, **but duplicates** quorum logic, identity-level self-approval checks (`CFM-14`), material-change invalidation, and `policy_snapshot` across 4+ tables.
- **Option C — Hybrid *(RECOMMENDED)*:** One shared `approval_requests` + append-only `approval_decisions` + `wedding_approval_thresholds` engine (built in **Phase 7**, reused in **Phase 9** & **Phase 10**) using **typed nullable FK columns** (`expense_version_id`, `announcement_version_id`, `walk_in_request_id` — added per phase with `CHECK (num_nonnulls(...) = 1)`), plus `UNIQUE (approval_request_id, approver_user_id)` and immutable `policy_snapshot JSONB`.
- **Security impact:** Prevents identity-level self-approval and quorum bypass uniformly across every domain while preserving real PostgreSQL `FOREIGN KEY` constraints.
- **Complexity / cost:** Medium; avoids duplicating subtle SoD triggers.

### `ARCH-DEC-02` — Planner Organisations, Team Members & Assignments
- **Context:** `PRD v1.2 §25` marks Professional Planner Workspace as an **MVP commitment**, and `DB Design v0.5 §4.1` defines `planner_organisations`, `planner_team_members`, and `planner_assignments`. However, `PDD v0.3`, `API v1.0`, and `Roadmap v1.0` omitted them.
- **Option A — Include minimal planner tables in Phase 4 (`0004`) *(RECOMMENDED)*:** Models agency grouping, active team roster, and explicit wedding assignments cleanly, separating planner identity from family membership (`PRD §7.4, §25.7`: planner exit revokes agency & team access in one step without deleting client data).
- **Option B — Rely on generic `scoped_role_assignments` only:** Fewer tables initially, **but cannot represent** planner business profile/branding (`§25.6`), team-wide revocation on planner exit (`§25.7`), or multi-wedding planner dashboard (`§25.1`).
- **Option C — Defer Planner Workspace past early pilot:** Valid only if you want Couple/Family-only MVP first (would temporarily override `PRD §25`).
- **Recommendation:** **Option A** (keeps schema aligned with `PRD §25`; planner UI can still roll out incrementally after `M3`/`M5`).

### `ARCH-DEC-03` — Placement of `idempotency_records`
- **Context:** `API-Foundation-Contract-v1.1.md §4.1–4.2` specifies `Idempotency-Key` on `POST /workspaces` and `POST /workspaces/{wid}/weddings` in **Phase 4**, yet `Roadmap v1.0` did not assign `idempotency_records` until Phase 9.
- **Option A — Add `idempotency_records` in Phase 4 (`0004`) *(RECOMMENDED)*:** Scope-keyed (`workspace_id` nullable for `POST /workspaces`, `actor_user_id NOT NULL`, `request_hash BYTEA(32)`, TTL `expires_at`), reused by Phase 6b invitations/RSVP, Phase 7 payments, Phase 8 uploads, and Phase 10 check-ins.
- **Option B — In-memory / Redis only:** Fails durability & atomicity across restarts/multiple workers (`POST` side effect could commit while key is lost).
- **Option C — Per-module idempotency columns only:** Works for single tables (`invitation_deliveries.idempotency_key`), awkward for multi-table atomic RPCs like `create_wedding_with_families`.
- **Recommendation:** **Option A** (small, single table; atomic inside same PG transaction as the business mutation).

### `ARCH-DEC-04` — Central `media_assets` Architecture
- **Context:** MVP attachments are needed in Phase 5 (`task_attachments`), Phase 7 (`financial_documents`, `vendor_documents`), Phase 8 (`website_assets`), and Phase 10 (`incident_attachments`), while full albums/galleries/guest uploads belong to Phase 8 / R2 (`PRD §22`).
- **Option A — Minimal `media_assets` in Phase 5 (`0005`), extended in Phase 8 (`0009`) *(RECOMMENDED)*:** Single source of truth for object key, checksum, MIME, size, quarantine/scan status, storage backend (`LOCAL`/`S3`), and workspace quota accounting; module tables hold real FKs (`media_asset_id → mmm.media_assets(wedding_id, id)`).
- **Option B — Per-module `storage_key` text columns until Phase 8:** Faster initially, **but forces** duplicating validation, checksums, malware quarantine, signed-URL audit, and 2-phase deletion logic across 5 tables — then migrating data in Phase 8.
- **Option C — Defer all attachments until Phase 8:** Delays usable MVP tasks/expenses/contracts.
- **Recommendation:** **Option A** (see [Cloud-Object-Storage-Architecture-v1.0.md](file:///c:/Make_My_Marriage/make-my-marriage/docs/architecture/Cloud-Object-Storage-Architecture-v1.0.md) §12).

### `ARCH-DEC-05` — Reusable `venues` vs Event-Specific `event_venues`
- **Context:** `PDD v0.3` has a dangling `events.venue_id` with no table. Indian weddings frequently host multiple functions (Haldi, Mehendi, Sangeet, Ceremony) at the same hotel/venue.
- **Option A — Wedding-scoped reusable `venues` table *(RECOMMENDED)*:** `venues (workspace_id, wedding_id, id, name, address, city, state, postal_code, country, map_url, capacity, contact_notes, visibility)` with `events.venue_id` referencing `(wedding_id, venue_id)`. Avoids duplicating addresses across events and keeps strict tenant isolation (never cross-wedding venue sharing!).
- **Option B — Inline columns / `event_venues` 1:1 per event:** Simple, **but duplicates** venue address/map data and breaks consistency when a venue contact or address updates.
- **Option C — Global platform venue directory:** Premature marketplace scope (out of MVP).
- **Recommendation:** **Option A** (+ note: keep optional `dress_code VARCHAR(120)` on `events` if desired for guest schedule/announcements).

### `ARCH-DEC-06` — Audit Table Separation & `COUPLE_ADMIN` Scope Enforcement
- **Context:** `PDD v0.3` has `audit_events` + `access_decision_audit`; `DB v0.5` adds `sensitive_access_events` + `authentication_events` + `permission_change_history`; `UDR-012 #8` grants `access.audit.view` to `WORKSPACE_OWNER` and scoped `COUPLE_ADMIN` with server-side redaction — exact `COUPLE_ADMIN` visibility across event classes is **not yet approved**.
- **Option A — Single monolithic `audit_events` table:** Mixes high-volume auth/deny events with business history; complicates retention & read-redaction.
- **Option B — Three focused append-only tables *(RECOMMENDED)*:**
  1. `mmm.audit_events` — business/state/permission/export mutations (with `visibility_scope` + `family_id` + `sensitivity_class`).
  2. `mmm.access_decision_audit` — authz `ALLOW`/`DENY` + sensitive-read audit (replaces `sensitive_access_events` with `is_sensitive_read BOOLEAN`).
  3. `mmm.authentication_events` — login/logout/verify/reset/session-revoke security events (written by `mmm_auth_executor`, zero tokens/hashes/digests).
  *(Plus proposed deny-by-default `COUPLE_ADMIN` matrix for `audit_events`: allow `WEDDING_SHARED` & explicitly assigned `FAMILY` metadata; **deny** `WORKSPACE`, unassigned `FAMILY`, `PRIVATE_FINANCE`, `PRIVATE_GUEST_PII`, `SECURITY_SENSITIVE`, and `MEDICAL_INCIDENT`.)*
- **Option C — Keep all 5 PDF tables separately:** Excessive overlap and maintenance overhead.
- **Recommendation:** **Option B**.

### `ARCH-DEC-07` — Workspace, Wedding & Family Scope Representation
- **Context:** `PDD v0.3` proposes a polymorphic `wedding_resources` registry (`resource_type`, `resource_id`) referenced by `role_assignment_scopes` (and omits `wedding_id` on `role_assignment_scopes`!).
- **Option A — Typed nullable FK columns on `role_assignment_scopes` *(RECOMMENDED)*:** Include `workspace_id`, `wedding_id`, and typed target columns (`family_id` in `0003`; add `event_id`, `planner_assignment_id`, `task_id`, `media_collection_id`, `finance_scope_family_id` as their phases arrive), guarded by `CHECK (num_nonnulls(...) = 1)` + real composite tenant FKs. **Retire `wedding_resources`.**
- **Option B — Fix `wedding_resources` with `(workspace_id, wedding_id)`:** Avoids `ALTER TABLE` when new resource types appear, **but PostgreSQL still cannot verify** that `(resource_type='EVENT', resource_id=x)` actually exists in `mmm.events` without custom triggers on every table.
- **Recommendation:** **Option A** — genuine database-enforced referential integrity & tenant isolation with zero dangling targets.

### `ARCH-DEC-08` — Canonical Notification Delivery States
- **Context:** `HLD v1.3 §24` has `queued, accepted, delivered, failed, unknown`; `SDD v1.3 §13.4` has `Created, Queued, Provider accepted, Delivered, Failed, Retried`; `PRD v1.2 §26.2` has `Queued, Processing, Accepted by provider, Delivered, Failed, Permanently undeliverable, Cancelled`.
- **Option A — Unified 8-state enum *(RECOMMENDED)*:**
  `QUEUED` · `PROCESSING` · `PROVIDER_ACCEPTED` · `DELIVERED` · `FAILED_RETRYABLE` · `FAILED_PERMANENT` · `UNKNOWN` · `CANCELLED`
  *(Separate physical handover enum on `invitation_deliveries`: `NOT_PREPARED`, `PREPARED`, `HANDED_OVER`, `DELIVERY_PENDING`, `CONFIRMED_RECEIVED`, `RETURNED`, `CANCELLED`. Separate phone call enum: `NOT_CALLED`, `ATTEMPTED`, `CONNECTED`, `COMMUNICATED`, `FOLLOW_UP_REQUIRED`, `UNREACHABLE`.)*
- **Option B — Keep separate enums per document:** Causes webhook/worker/UI drift and risks falsely marking `PROVIDER_ACCEPTED` as `DELIVERED`.
- **Recommendation:** **Option A** (faithfully implements `PRD §14.3, §14.4, §14.15, §26.2` + `HLD §24` `UNKNOWN` state).

### `ARCH-DEC-09` — Couple Admin Offline RSVP vs Summary-Only Privacy Rule
- **Conflict:** `PRD v1.2 §7.3` (p.6) restricts `COUPLE_ADMIN` to **summary-only** views of private Bride/Groom guest records (no contacts/addresses/notes). `PRD v1.2 §14.8` (p.17) allows `COUPLE_ADMIN` to enter offline RSVPs *"within existing guest-record access"* without expanding private access.
- **Option A — Allow `COUPLE_ADMIN` offline RSVP on all guests by returning name-only stub:** Leaks restricted guest identities to `COUPLE_ADMIN` and weakens `§7.3`.
- **Option B — Strict privacy default *(RECOMMENDED)*:** `COUPLE_ADMIN` can record offline RSVPs **only** for `SHARED`/`MUTUAL` guests, or for `BRIDE`/`GROOM` private guests **when explicitly granted `FAMILY_ORGANISER` or `rsvp.manage_family` scope for that family**. Otherwise, the owning family's `FAMILY_ORGANISER` records it.
- **Option C — Broaden `COUPLE_ADMIN` to see all guest names:** Reverses `PRD §7.3` and `RPM v1.1 §4.2`.
- **Recommendation:** **Option B** — zero hidden privacy escalation; preserves `§7.3` and `§14.8` simultaneously.

### `ARCH-DEC-10` — Support, Disputes & Restricted Administrator Access
- **Context:** `PRD v1.2 §30` (pp.41–42) marks support requests, permission/ownership disputes, and time-limited audited admin support access as an **MVP operational foundation**, yet **zero** tables exist in `DB v0.5`, `PDD v0.3`, `RPM v1.1`, `PC v1.0`, or `API v1.0`.
- **Option A — Build full platform support/admin schema in Phase 3:** Heavy premature scope before any real pilot users exist.
- **Option B — Minimal launch-gate schema in Phase 11 (`0012`) *(RECOMMENDED)*:** Add `support_requests`, `support_dispute_events`, and `emergency_access_grants` (time-limited, reason-mandatory, dual-reviewed, read-only scoped, zero unrestricted browsing of private family finance/guest PII) before **`M5b` / Phase 11**. During local synthetic-data dev, support is handled manually outside the app.
- **Option C — Skip support tables entirely:** Fails `PRD §30` / `§37 #34` acceptance criteria at launch.
- **Recommendation:** **Option B**.

---

## Companion Open Item Carried Over From `Phase 3 Draft v0.2`
- **`add_family_membership` Phase 3 extension (`UDR-012 #7`):** Keep `WORKSPACE_OWNER`-only in `0002`; decide whether `0003` enables scoped `COUPLE_ADMIN` add-only via `scoped_role_assignments` + `role_assignment_scopes (family_id)`.
- **`WEDDING_GUEST` system role seed:** Decide whether `WEDDING_GUEST` stays seeded in `roles` (for optional registered guest accounts) while keeping accountless guest links separate via `guest_sessions`.
- **Direct `end_family_membership` (`POST .../family-memberships/{fmid}/end`):** Remains **deferred** (no runtime function/`EXECUTE` grant).
