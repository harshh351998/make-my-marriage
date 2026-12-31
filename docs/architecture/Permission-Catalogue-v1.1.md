# Permission Catalogue v1.1 — Foundation & Approved Role Matrix

**Prepared:** 2026-12-27  
**Revised:** 2026-12-27 (`UDR-012` — all 13 explicit permission sub-decisions **APPROVED**)  
**Supersedes:** Reconciles `Make My Marriage — Role and Permission Matrix.pdf` v1.1 (12 Dec 2026) and `Permission Catalogue and Role Mapping.pdf` v1.0 (12 Dec 2026) for Phase 3–4 implementation.  
**Status:** **APPROVED for Phase 3–4 foundation slice** (no unapproved permissions introduced; Phase 5–10 detailed route maps deferred to their respective phases).

---

## 1. Core Principles & Evaluation Order

Every protected API operation evaluates access **server-side in FastAPI** (and enforces tenancy/ownership/history invariants in PostgreSQL):
1. Authenticate user session cookie (32-byte `BYTEA` SHA-256 digest validated in DB) or guest session.
2. Verify `account_status = 'ACTIVE'`, `email_verified_at IS NOT NULL`, `revoked_at IS NULL`, DB-clock expiry (`idle_expires_at`, `absolute_expires_at`), and `user_sessions.credential_version = users.credential_version`.
3. Resolve target workspace & wedding and verify tenant membership (never trust client-supplied IDs alone).
4. Evaluate active roles, exact `workspace_membership_id`-linked family memberships (**effective-access predicate required:** `fm.status = 'ACTIVE' AND wm.status = 'ACTIVE' AND f.lifecycle_status = 'ACTIVE' AND w.lifecycle_status = 'ACTIVE' AND ws.lifecycle_status = 'ACTIVE'` — an `ACTIVE` `family_memberships` row referencing an `ENDED` workspace membership grants **zero** access under approved **`DFR-15` Option C**, and one referencing a `SUSPENDED` workspace membership grants **zero** access under independently approved **`DFR-16`**, both 2026-12-28), and scoped assignments. Enforced in **authoritative DB functions AND FastAPI access evaluator**, never frontend/API filtering alone.
5. Check permission code (`module.resource.action`), resource ownership, visibility, field-level projection, explicit deny rules, and separation-of-duties (identity-level self-approval ban).
6. **Deny by default:** any evaluation ambiguity or error denies access.

*Note:* PostgreSQL **database** roles (`mmm_app`, `mmm_auth_app`, etc.) are completely distinct from the 10 **application** roles below.

---

## 2. Canonical 10-Role Codes & Scopes

| Role Code | Display Name | Scope |
|---|---|---|
| `WORKSPACE_OWNER` | Workspace Owner | Workspace (singular active owner per `ACTIVE` workspace; multiple weddings allowed) |
| `COUPLE_ADMIN` | Couple Admin | Assigned wedding (summary-only private guest access by default; **excluded** from workspace update & workspace-member suspend/restore/end) |
| `FAMILY_ORGANISER` | Family Organiser | Assigned family membership (`BRIDE` or `GROOM`) |
| `FAMILY_FINANCIAL_APPROVER` | Family Financial Approver | Assigned private family finance & financial approval **only** (`A`); denied all other permissions unless separately approved |
| `PROFESSIONAL_PLANNER` | Professional Planner | Explicitly assigned wedding(s) only |
| `PLANNER_TEAM_MEMBER` | Planner Team Member | Assigned planner project/event/task scope |
| `FAMILY_VIEWER` | Family Viewer | Assigned family membership (read-only by default; **no** private guest access; **no** incident browsing) |
| `EVENT_LEAD` | Event Lead | Assigned event and operational period |
| `CHECKIN_STAFF` | Check-in Staff | Assigned event and temporary check-in period (minimal guest data) |
| `WEDDING_GUEST` | Wedding Guest | Own invitation, household delegations, published announcements intended for them, and submitting restricted incident reports (no browsing) |

---

## 3. Approved 10-Role Matrix (`UDR-012` — 13/13 Decisions Applied)

Legend: `G` = Granted within scope · `A` = Scoped assignment only · `C` = Conditional · `—` = Denied / not granted by default.

| Group | `OWNER` | `COUPLE_ADMIN` | `FAM_ORG` | `FIN_APPROVER` | `PLANNER` | `PLAN_TEAM` | `FAM_VIEWER` | `EVENT_LEAD` | `CHECKIN` | `GUEST` |
|---|---|---|---|---|---|---|---|---|---|---|
| **Workspace administration** | `G` | `—` *(excluded from update & member ops)* | `—` | `—` | `—` | `—` | `—` | `—` | `—` | `—` |
| **Family management** | `C` | `C` *(assigned families only)* | `G` *(own family scope — **explicitly does NOT grant `family.member.add`, direct membership termination, or unlisted permissions**)* | `—` | `—` | `—` | `—` | `—` | `—` | `—` |
| **Shared guest records** | `G` | `G` | `C` | `—` | `A` | `A` | `C` | `A` | `A` (min) | `—` |
| **Family-private guest records** | `C` | `—` *(summary only)* | `G` | `—` | `—` | `—` | **`—` (Denied)** | `—` | `—` | `—` |
| **Shared finance** | `C` | `G` | `C` | **`—` (Denied unless separately approved)** | `C` | `—` | `—` | `—` | `—` | `—` |
| **Private family finance** | `—` | `—` | `—` | **`A` (assigned only)** | `—` | `—` | `—` | `—` | `—` | `—` |
| **Financial approval** | `A` | `A` | `—` | **`A` (assigned only)** | `—` | `—` | `—` | `—` | `—` | `—` |
| **Announcements** | `G` | `G` | `C` | `—` | `C` | `—` | **`C` (shared/published view only)** | `C` (req) | `—` | **`C` (published intended for them only)** |
| **Incidents** | `G` | `G` | `C` | `—` | `A` | `A` | **`—` (cannot browse)** | `A` | `C` (report) | **`C` (submit restricted report only; cannot browse)** |
| **Access administration** | `G` | `C` *(scoped audit read)* | **`—`** *(audit access restricted to `OWNER` & scoped `COUPLE_ADMIN`; do not expand)* | `—` | `—` | `—` | `—` | `—` | `—` | `—` |

### Summary of Approved `UDR-012` Sub-Decisions (1–13)
1. **Family-private guest visibility:** `FAM_VIEWER` = **deny (`—`)**.
2. **`FAMILY_FINANCIAL_APPROVER`:** Restored with **`A` only** for assigned private family finance and financial approval; **deny (`—`)** all other permissions unless separately approved.
3. **`FAM_VIEWER` announcements:** May view **shared/published** announcements only.
4. **`GUEST` announcements:** May view **published announcements intended for them** only.
5. **`workspace.record.create`:** Verified, authenticated `ACTIVE` user only.
6. **`wedding.record.create`:** `WORKSPACE_OWNER` only.
7. **`family.member.add`:** Scoped `COUPLE_ADMIN` can **add** members **only** to explicitly assigned families; target must hold eligible membership in the **same workspace**; **no** implicit cross-family access. *(Direct termination of family memberships is deferred pending an explicit permission decision.)*
8. **Wedding audit read:** `WORKSPACE_OWNER` and explicitly scoped `COUPLE_ADMIN`, with mandatory **server-side redaction**.
9. **No public `family.create` endpoint:** `BRIDE` and `GROOM` families are created **atomically** only through `create_wedding_with_families`.
10. **Session management (Phase 3):** Include `GET /auth/sessions`, `DELETE /auth/sessions/{id}`, and `POST /auth/logout-all`. Users can manage **only their own** sessions.
11. **Workspace admin exclusion:** `COUPLE_ADMIN` is **excluded** from workspace update (`PATCH /workspaces/{wid}`) and workspace-member suspend/restore/end operations.
12. **Duplicate export code removed:** Keep **`report.finance.export`**; remove **`finance.report.export`**.
13. **Incidents:** `FAM_VIEWER` **cannot browse** incidents (`—`). `GUEST` can **submit restricted incident reports** but **cannot browse** incident records.

- **Broad category boundary (`FAMILY_ORGANISER`):** `G` on the high-level **Family management** summary row reflects the source `PC v1.0 §6` domain grouping only; it **does NOT grant `family.member.add`, direct family-membership termination, or any unlisted permission** unless separately approved (deny by default).
- **Financial Approver (`FAMILY_FINANCIAL_APPROVER`):** Separate from `FAMILY_ORGANISER`; nominated/accepted by that family (`WORKSPACE_OWNER` only records appointment, cannot unilaterally appoint/replace). Identity-level self-approval ban across dual roles (`CFM-14`).
- **Guest access (`WEDDING_GUEST`):** No mandatory account; opaque hashed links + OTP for sensitive actions; never views other households' private data, internal schedules, private family finance, announcements not intended for them, or incident records.
- **Incident reporting:** Medical/security/personal details strictly restricted; guest-facing updates never expose internal incident notes. Emergency services must never be delayed by app workflow.
- **Announcement visibility:** Sender cannot self-approve; significant schedule/venue/cancellation notices require 2 independent Couple Admin approvals.

---

## 4. Permission Naming Conventions & Deduplication

- **Canonical pattern:** 3-segment `module.resource.action` (standard actions: `view`, `create`, `update`, `delete`, `manage` [never wildcard], `assign`, `approve`, `reject`, `publish`, `export`, `upload`, `moderate`, `revoke`, `review`).
- **Duplicate removed:** Keep **`report.finance.export`** (`PC v1.0 §5.15`); remove **`finance.report.export`** (`PC v1.0 §5.7`).
- **Legacy 2-segment codes:** `PC v1.0 §5.1` `workspace.view` is replaced by canonical **`workspace.record.view`**; `PC v1.0 §5.2` `family.view` is replaced by canonical **`family.record.view`**. Remaining later-module 2-segment codes (Phases 5–10) are normalized when each module is implemented.
- **Database & evaluator rule:** The database and permission evaluator **must use ONLY canonical three-segment codes**. Documentation aliases (`workspace.create`, `wedding.create`) are strictly documentation-only and must never be stored in `permissions` or checked in code.

### Approved Foundation Permission Codes (Phase 3–4 Only)

| Code | Scope | Allowed Role / Rule | Status |
|---|---|---|---|
| `workspace.record.create` *(doc-only alias: `workspace.create`)* | Platform | Verified, authenticated `ACTIVE` user only (`CFM-12`) | **Approved** (`UDR-012 #5`) |
| `workspace.record.view` *(replaces legacy `PC v1.0` `workspace.view`)* | Workspace | Active workspace member | **Approved** |
| `workspace.settings.update` | Workspace | `WORKSPACE_OWNER` **only** (`COUPLE_ADMIN` excluded) | **Approved** (`UDR-012 #11`) |
| `workspace.member.view` | Workspace | Active workspace member | **Approved** |
| `workspace.member.manage` | Workspace | `WORKSPACE_OWNER` **only** (`COUPLE_ADMIN` excluded; `CFM-07` blocks active owner) | **Approved** (`UDR-012 #11`) |
| `wedding.record.create` *(doc-only alias: `wedding.create`)* | Workspace | `WORKSPACE_OWNER` **only** (active workspace required) | **Approved** (`UDR-012 #6`) |
| `wedding.record.view` | Wedding | Authorised wedding access | **Approved** |
| `wedding.settings.update` | Wedding | `WORKSPACE_OWNER` / scoped `COUPLE_ADMIN` | **Approved** |
| `family.record.view` *(replaces legacy `PC v1.0` `family.view`)* | Wedding / Family | Authorised wedding access (metadata only; no private records) | **Approved** |
| `family.member.view` | Wedding / Family | Authorised wedding / assigned family access | **Approved** |
| `family.member.add` *(narrowed from `family.member.manage`)* | Family (exact `workspace_membership_id`) | Scoped `COUPLE_ADMIN` may **add** members only to explicitly assigned families; target must hold eligible membership in same workspace; no implicit cross-family access. *(Direct **ending** of family memberships is **deferred** pending an explicit permission decision — see §7.)* | **Approved for add only** (`UDR-012 #7`) |
| `access.audit.view` | Wedding | `WORKSPACE_OWNER` and explicitly scoped `COUPLE_ADMIN` (**server-side redaction required**) | **Approved** (`UDR-012 #8`) |

### Explicit Policy on `family.create`
- **No public `family.create` endpoint** (`UDR-012 #9`). `BRIDE` and `GROOM` families are created **atomically** only through `create_wedding_with_families` (`CFM-10`).

---

## 5. Denial Semantics (Consistent Across API)

| HTTP Status | Meaning | When Used |
|---|---|---|
| **`401 Unauthorized`** | Unauthenticated / invalid session | Missing, malformed, expired, revoked, or `credential_version`-mismatched session cookie; invalid login creds (generic) |
| **`403 Forbidden`** | Authenticated, not permitted | Unverified `PENDING_EMAIL` calling `POST /workspaces`; valid workspace/wedding member lacking required permission/role (incl. `COUPLE_ADMIN` on workspace update/member ops, cross-family `family.member.add`, or `FAM_VIEWER` on private guests/incidents); CSRF failure |
| **`404 Not Found`** | Absent or concealed cross-tenant resource | Non-member, `ENDED`/`SUSPENDED` member, unassigned planner, wrong workspace/wedding ID, or another user's session ID (anti-enumeration — never leak existence) |
| **`409 Conflict`** | Valid permission, invalid state/invariant | Attempting to suspend/end pointed-to active owner (`CFM-07`); attempting to restore `ENDED` period (`CFM-09`); duplicate open period; wedding creation on `INACTIVE` workspace; mismatched `workspace_membership_id` |

---

## 6. Phase 3–4 Endpoint-to-Permission Mapping (Approved)

| Method & Path | Auth / Permission | Denials | Status |
|---|---|---|---|
| `POST /api/v1/auth/register` | Public | `422` validation; `429` rate limit; generic non-enumerating response on duplicate | **Approved** (`UDR-005`) |
| `POST /api/v1/auth/email/verify` | Single-use emailed token | `400`/`401` generic on invalid/expired/replayed token | **Approved** (`UDR-005`) |
| `POST /api/v1/auth/email/resend` | Public (email only) | Always generic `202`; `429` rate limit | **Approved** (`UDR-005`) |
| `POST /api/v1/auth/login` | Public (email + password) | Generic `401` for bad creds or non-`ACTIVE` state; `429` rate limit | **Approved** (`UDR-005`) |
| `POST /api/v1/auth/logout` | Session cookie + CSRF | `401` invalid session; `403` bad CSRF | **Approved** (`UDR-004`/`006`) |
| `GET /api/v1/auth/sessions` | Session cookie (own sessions only) | `401` invalid session (never returns `secret_hash`) | **Approved** (`UDR-012 #10`) |
| `DELETE /api/v1/auth/sessions/{id}` | Session cookie + CSRF (own sessions only) | `401` invalid; `403` bad CSRF; `404` another user's session | **Approved** (`UDR-012 #10`) |
| `POST /api/v1/auth/logout-all` | Session cookie + CSRF (own sessions only) | `401` invalid; `403` bad CSRF | **Approved** (`UDR-012 #10`) |
| `GET /api/v1/auth/me` | Session cookie | `401` invalid session | **Approved** (`UDR-006`) |
| `POST /api/v1/auth/password/forgot` | Public | Always generic `202`; `429` rate limit | **Approved** (`UDR-005`) |
| `POST /api/v1/auth/password/reset` | Single-use emailed token | `400` generic invalid/expired/replayed; never verifies or reactivates | **Approved** (`UDR-005`) |
| `POST /api/v1/workspaces` | Verified `ACTIVE` + `workspace.record.create` + CSRF | `401` invalid session; `403` unverified `PENDING_EMAIL` | **Approved** (`UDR-012 #5`) |
| `GET /api/v1/workspaces` | Verified `ACTIVE` | Returns only authorised workspaces | **Approved** |
| `GET /api/v1/workspaces/{wid}` | Active WS member + `workspace.record.view` | `404` non-member/`ENDED`/`SUSPENDED` | **Approved** |
| `PATCH /api/v1/workspaces/{wid}` | `WORKSPACE_OWNER` only + `workspace.settings.update` + CSRF | `403` `COUPLE_ADMIN`/non-owner; `404` cross-tenant | **Approved** (`UDR-012 #11`) |
| `GET /api/v1/workspaces/{wid}/members` | Active WS member + `workspace.member.view` | `404` non-member | **Approved** |
| `POST /api/v1/workspaces/{wid}/members/{mid}/suspend` | `WORKSPACE_OWNER` only + `workspace.member.manage` + CSRF | `409` active owner (`CFM-07`); `403` `COUPLE_ADMIN`/non-owner. **Approved `DFR-16` (2026-12-28):** linked `ACTIVE` `family_memberships` remain `ACTIVE` unchanged (no termination event); effective access denied while `wm.status <> 'ACTIVE'` | **Approved** (`UDR-012 #11`, `DFR-16`) |
| `POST /api/v1/workspaces/{wid}/members/{mid}/restore` | `WORKSPACE_OWNER` only + `workspace.member.manage` + CSRF | `409` `ENDED`/conflicting open period (`CFM-09`); `403` `COUPLE_ADMIN`/non-owner. **Approved `DFR-16` (2026-12-28):** restores effective access eligibility for existing `ACTIVE` `family_memberships` (no new row created) | **Approved** (`UDR-012 #11`, `DFR-16`) |
| `POST /api/v1/workspaces/{wid}/members/{mid}/end` | `WORKSPACE_OWNER` only + `workspace.member.manage` + CSRF | `409` active owner (`CFM-07`); `403` `COUPLE_ADMIN`/non-owner. **Approved `DFR-15` Option C (2026-12-28):** linked `ACTIVE` `family_memberships` remain `ACTIVE` unchanged (no `WORKSPACE_MEMBERSHIP_ENDED` event); effective access is disabled because `wm.status <> 'ACTIVE'` | **Approved** (`UDR-012 #11`, `DFR-15` Option C) |
| `POST /api/v1/workspaces/{wid}/weddings` | `WORKSPACE_OWNER` only + active WS + `wedding.record.create` + CSRF | `409` inactive WS; `403` non-owner; `404` cross-WS | **Approved** (`UDR-012 #6`) |
| `GET /api/v1/workspaces/{wid}/weddings` | Active WS member | `404` non-member/`ENDED`/`SUSPENDED` WS member; returns only authorised weddings | **Approved** |
| `GET /api/v1/weddings/{wd}` | Wedding access + `wedding.record.view` | `404` unassigned/cross-tenant/`ENDED`/`SUSPENDED` WS member | **Approved** |
| `PATCH /api/v1/weddings/{wd}/settings` | `OWNER`/`COUPLE_ADMIN` + `wedding.settings.update` + CSRF | `403` other roles | **Approved** |
| `GET /api/v1/weddings/{wd}/families` | Wedding access + `family.record.view` | `404` cross-tenant | **Approved** |
| `GET /api/v1/weddings/{wd}/families/{fid}/memberships` | Wedding/family access + `family.member.view` | `403`/`404` cross-family or cross-tenant | **Approved** |
| `POST /api/v1/weddings/{wd}/families/{fid}/memberships` | `family.member.add` (scoped `COUPLE_ADMIN` — assigned family only; eligible same-workspace target) + CSRF | `409`/`422` missing/mismatched `workspace_membership_id`; `403` unassigned family/cross-family | **Approved** (`UDR-012 #7`) |
| `POST /api/v1/weddings/{wd}/family-memberships/{fmid}/end` | *Not enabled in Phase 4* | Deferred pending explicit permission decision (`UDR-012 #7` approved **adding** members only; do not extend silently). Under **approved `DFR-15` Option C (2026-12-28)**, workspace-membership end never terminates linked family rows; effective access is disabled via `wm.status = 'ACTIVE'`. | **Deferred — pending explicit decision** |
| `GET /api/v1/weddings/{wd}/audit-events` | `access.audit.view` (`WORKSPACE_OWNER` & explicitly scoped `COUPLE_ADMIN`) | `403` other roles; server-side redacted output only | **Approved** (`UDR-012 #8`) |

---

## 7. Explicitly Deferred Permissions & Workflows

- **Ownership transfer (`workspace.transfer_ownership`):** Deferred (`CFM-08` / `DFR-01`). No endpoint or function.
- **Direct family-membership termination (`POST /weddings/{wd}/family-memberships/{fmid}/end`):** Deferred pending explicit permission decision (`UDR-012 #7` authorised adding members only; **no runtime function or `EXECUTE` grant exists**). Independently approved 2026-12-28: **`DFR-15` Option C** (`ENDED`) and **`DFR-16`** (`SUSPENDED`) both leave linked `family_memberships` rows `ACTIVE` with no termination event; effective access is disabled via the DB/API effective-access predicate.
- **Public `family.create` endpoint:** Prohibited in Phase 4 (`UDR-012 #9` / `CFM-10`).
- **Family deactivation (`family.deactivate`):** Deferred (`DFR-03`). No endpoint or grant.
- **Admin account lifecycle endpoints (`SUSPENDED` / `LOCKED` / `DEACTIVATED`):** Deferred (`DFR-06`, `DFR-07`).
- **Phone verification (`/auth/phone/verify`) & mobile token permissions:** Deferred (`UDR-006` / Phase 12).
- **Phase 5–10 module permission maps:** Mapped when each module is designed (`events`, `guests`, `rsvp`, `finance`, `vendors`, `catering`, `website`, `media`, `comms`, `checkin`, `incidents`, `reports`).
- **Emergency break-glass (`access.emergency.*`):** Deferred to Phase 11 / post-pilot.
