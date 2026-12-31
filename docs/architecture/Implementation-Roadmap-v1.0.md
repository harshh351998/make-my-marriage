# Implementation Roadmap v1.0 — Dependency-Aware Plan

**Prepared:** 2026-12-27  
**Revised:** 2026-12-27 (final Phase 0 review: synthetic vs real-data pilot gates & Phase 5/6 parallel prep)  
**Architecture Constraints Preserved:** Modular monolith · Next.js / React / TypeScript · Python / FastAPI / Pydantic 2 · SQLAlchemy 2.x · Alembic · PostgreSQL 18.7 (port `5434`, native Windows, PG 14 & 19 untouched) · No Docker · ₹0 additional development spending target · No microservices, Redis, Kafka, RabbitMQ, or Kubernetes · Future React Native + Expo mobile client on same `/api/v1` API.

---

## Key Planning Principles

1. **Usable early pilot ≠ all future modules.** A real wedding can pilot on **Phases 0–6** (accounts, workspace/wedding/family privacy, events/schedules/tasks, guests/households, invitations via local/mock email, hybrid RSVP). Phases 7–10 (Finance, Website/Media, Full Comms/Exports, Wedding-Day Ops) are **modular MVP add-ons** shipped incrementally per pilot need — never blocking an early pilot.
2. **Incremental acceptance milestones (`M1`–`M5`), not one big gate.** Every core phase proves its slice before the next builds on it.
3. **Minimal outbox vs. full communications separated cleanly.** Phase 6 introduces only a **minimal DB outbox table + simple single-file invitation sender** (using local SMTP/mock). Full communications (consent history, announcement approval quorum, WhatsApp/SMS adapters, dead-letter/replay UI, reporting/exports) live in **Phase 9** and do **not** block Phase 6 or an early pilot.
4. **No premature provider abstractions or speculative infrastructure.**
   - Email uses a thin single-method Python protocol backed by an in-memory fake (tests) and a local SMTP capture sink (manual dev).
   - Media (Phase 8) writes directly to a local directory behind a tiny storage module; **do not** install S3 SDKs or build multi-cloud adapters until a production host is actually selected.
   - Do **not** build WhatsApp, SMS, Maps, Livestream, or AI SDK wrappers before real providers/budgets are approved.

---

## Dependency Graph

```text
Phase 0 (Section B Decisions, PDD v1.0 & Foundation Docs)
   │
   ▼
Phase 1 (Repo Foundation — DONE, commit a31e6a0)
   │
   ▼
Phase 2 (PG 18.7 Bootstrap, Foundation Migrations & Proof Tests) ──► [M1: DB Isolation & Concurrency Proof]
   │
   ▼
Phase 3 (Auth, Sessions, Verification & Core AuthZ Engine)        ──► [M2: Verified Auth & Session Flow]
   │
   ▼
Phase 4 (Workspaces, Weddings, Memberships & Families)            ──► [M3: Multi-Wedding & Family Privacy]
   │
   ├──► Phase 5 (Events, Schedules & Tasks)                       ──► [M4: Events & Schedule Separation]
   │        │
   └──► Phase 6a (Guest/Household Schema Prep — parallel OK)      ──┐
            │                                                        ▼
            └────────────────────────► Phase 6b (Event Invitations, [M5a: Synthetic-Data Pilot]
                                                 Links/OTP, Hybrid  ──► [M5b: Controlled Real-Data
                                                 RSVP & min outbox)          Pilot Gate — extra privacy/
                                                                             security entry criteria]
                   │
      ┌────────────┼────────────┬─────────────────┐
      ▼            ▼            ▼                 ▼
Phase 7       Phase 8      Phase 9           Phase 10
(Finance,     (Website &   (Full Comms,      (Wedding-Day Ops:
Vendors &     Local Media)  Announcements,    QR Check-in, Offline
Catering)                   Hardened Worker   Fallback & Incidents)
                            & Exports)
      └────────────┴────────────┴─────────────────┘
                   │
                   ▼
Phase 11 (Hardening, Privacy/DPDP, Hosting Choice & Public Production Launch)
                   │
                   ▼
Phase 12 (Post-MVP: Mobile App [Expo], AI Coordinator, Ownership Transfer, R2/R3)
```

*(Note: Phase 9 depends on **Phase 6**'s minimal outbox table — not on Phase 7 or Phase 8 — except that **export/reporting rules** for finance or media land only once Phase 7 or 8 exists. Phase 7, 8, 9, and 10 are independently adoptable once `M5` passes.)*

---

## Incremental Acceptance Milestones (Replacing One Giant Vertical-Slice Gate)

| Milestone | Completed After | Concrete Proof (Stop/Go Check) |
|---|---|---|
| **`M1` — DB Isolation & Concurrency** | Phase 2 | Clean `alembic upgrade head` on disposable PG 18.7; catalog ownership/ACL verified; temp grants revoked; direct SQL as `mmm_app` denied on auth/history/context; two-session owner/family/token race tests pass. |
| **`M2` — Verified Auth & Session Flow** | Phase 3 | Register → verify via local sink → login cookie (`HttpOnly`, `SameSite`) → `/auth/me` → CSRF rejection → password reset revokes all sessions & bumps `credential_version` → zero tokens/digests in logs. |
| **`M3` — Multi-Wedding & Family Privacy** | Phase 4 | Unverified user blocked from creating workspace; verified user creates workspace + wedding atomically (`BRIDE`+`GROOM` active); active owner suspend/end blocked; User B denied access to User A's workspace/wedding/private family records. |
| **`M4` — Events & Schedule Separation** | Phase 5 | Multiple events created with UTC + IANA timezone; internal schedule edit does **not** alter guest-facing schedule; stale `If-Match` returns `412`; cross-wedding FKs rejected. |
| **`M5a` — Synthetic-Data Pilot Gate** | Phase 6b | Full core web flow runs end-to-end using **synthetic test data only** (register → workspace/wedding → invite member → family scope → event → household/guests → queue invitation → OTP/RSVP → prove cross-family, cross-wedding, and Couple-Admin-summary-only denials). Zero real personal data. |
| **`M5b` — Controlled Real-Data Pilot Gate** | Phase 6b + Privacy/Security Gate | **Mandatory before ANY real wedding guest/family personal data enters the system:** (1) HTTPS/TLS + private DB network access (no open port `5434`); (2) Secrets stored outside Git with rotation & revocation runbook; (3) **`UDR-003` real-data pilot decision explicitly resolved** (currently **UNRESOLVED** — note: a separate OS-isolated auth process reduces exposure to a compromised business API process, **but does NOT prevent arbitrary session creation if `mmm_auth_app` itself is compromised**; therefore, before any real personal data is admitted, either **explicitly accept the `mmm_auth_app` residual risk** or adopt a **stronger trust mechanism**, and note detection/alerting does *not* prevent the attack); (4) Verified log/exception/SQL redaction (zero raw tokens, cookies, digests, or guest PII); (5) Automated backups + **tested restore**; (6) Privacy/consent notice & manual data-deletion/breach-response procedure for pilot participants (India DPDP-aware); (7) Guest contact encryption key management verified. |

---

## Phase-by-Phase Plan (Explicit Entry & Exit Criteria)

### Phase 0 — Architecture Sign-Off & Foundation Specs *(CLOSED for Local Synthetic-Data Phase 2 Review)*
- **Pilot Tier:** Core Pilot prerequisite.
- **Entry Criteria:** Audit complete (`Comprehensive-Source-Reconciliation-Report-v1.0.md`, `Current-Project-Status-v1.0.md`, `Unresolved-Decisions-and-Approval-Register-v1.0.md`).
- **Objective:** Close Phase 0 approvals and deliver the four Phase 2-ready technical specifications fixing `PDD v0.9` defects. *(Approved: `UDR-001` w/ proof obligations, `UDR-002`, `UDR-003` **local synthetic-data dev ONLY**, `UDR-004` w/ mandatory proof tests, `UDR-005`, `UDR-006`, `UDR-008a`, `UDR-008b`, **`UDR-012` [all 13 sub-decisions approved]**.)*
- **Deliverables (drafted 2026-12-27):** `docs/architecture/Physical-Database-Design-v1.0.md`, `docs/database/Database-Bootstrap-and-Migration-Specification-v1.0.md`, `docs/architecture/Permission-Catalogue-v1.1.md`, `docs/api/API-Foundation-Contract-v1.1.md` (omitting deferred `POST .../ownership-transfer` per `CFM-08`).
- **Exit Criteria:** **MET for Phase 0 decisions** (`UDR-001`, `UDR-002`, `UDR-004`, `UDR-005`, `UDR-006`, `UDR-008a`, `UDR-008b`, `UDR-012` approved; `UDR-003` approved for local synthetic-data dev ONLY). **Remaining gate before Phase 2 execution:** explicit user authorization to begin PostgreSQL 18.7 bootstrap & Alembic migrations. *(Real-data pilot & public production `UDR-003` remain explicitly UNRESOLVED for `M5b` / Phase 11.)*
- **Required Tests:** Document cross-reference check only.
- **Main Risks:** Over-specifying Phases 7–10 now (mitigate: lock foundation slice only); treating local-only `UDR-003` approval as pilot/prod approval (prohibited).
- **Complexity:** Medium.
- **User Approval Required:** **Phase 2 execution authorization only** (all Phase 0 decisions approved except `UDR-003` pilot/prod).

---

### Phase 1 — Repository Foundation *(COMPLETED)*
- **Pilot Tier:** Core Pilot foundation.
- **Entry Criteria:** Project kickoff.
- **Deliverables:** Commit `a31e6a0` (`apps/web`, `services/api`, `.github/workflows/checks.yml`, `.env.example`, `README.md`, 13 unit tests).
- **Exit Criteria:** All backend/frontend checks pass locally on Windows with zero Docker *(re-verified 2026-12-27: Ruff, 13/13 Pytest, ESLint, `tsc`, `next build` all exit `0`)*.
- **Complexity:** Low.
- **User Approval Required:** No.

---

### Phase 2 — PG 18.7 Bootstrap, Foundation Migrations & Proof Tests (`M1`)
- **Pilot Tier:** Core Pilot.
- **Entry Criteria:** Phase 0 exit criteria met + explicit go-ahead to bootstrap PostgreSQL 18.7 on port `5434` (leaving PG 14 & 19 untouched).
- **Objective:** Provision native PG 18.7 roles/databases safely, write reviewed Alembic foundation revisions, and empirically prove DB isolation & concurrency.
- **Deliverables:**
  - Verified PG 18.7 port `5434` endpoint + local ignored `.env` files (separate `MMM_AUTH_DB_*` configuration required per approved `UDR-001` 7-role model).
  - SQLAlchemy 2.x models in `services/api/app/db/` imported explicitly in `app/db/base.py`.
  - Reviewed Alembic revisions: `users`, `user_sessions`, verification/reset challenge tables, `workspaces` (nullable-in-tx owner pointer), `workspace_memberships` (`IN ('ACTIVE','SUSPENDED')` open-period index), `workspace_ownership_history`, `workspace_membership_events`, `weddings`, `wedding_settings`, `families`, `family_memberships` (exact `workspace_membership_id` FK), `family_membership_events`, `family_lifecycle_history`, `operation_contexts`, composite FKs, deferred triggers, `SECURITY DEFINER` functions (fixed `search_path`), explicit ACLs / `PUBLIC` revocations.
  - `alembic/env.py` `session_user`/`current_user` guards + disposable PG 18.7 test fixture (`make_my_marriage_test_<run_id>`).
- **Exit Criteria (`M1`):** Clean upgrade on empty disposable PG 18.7; catalog owners/ACLs match spec; temp migration privileges revoked & verified; direct SQL denials pass; all two-session race tests pass under `READ COMMITTED`; zero tokens/passwords in logs.
- **Required Tests:** Empty-DB upgrade, catalog ACL checks, direct-SQL negative tests, deferred trigger rollback, two-session concurrency races (`TPO-03`).
- **Main Risks:** `SECURITY DEFINER` privilege leak; crash leaving temp role memberships open; Windows ACL on PG 18 data dir.
- **Complexity:** High.
- **User Approval Required:** **Yes** (explicit go-ahead before touching PG 18.7).

---

### Phase 3 — Authentication, Sessions, Verification & Core AuthZ Engine (`M2`)
- **Pilot Tier:** Core Pilot.
- **Entry Criteria:** `M1` passed + local SMTP capture sink chosen (`DFR-02`).
- **Objective:** Deliver secure web cookie authentication (with CSRF & Next.js same-origin proxy), email verification, password reset, and centralized RBAC/ABAC engine core.
- **Deliverables:** `/api/v1` router, standard response/error envelopes, request-ID middleware, Argon2id hashing, Python `secrets.token_bytes(32)` + SHA-256 service, thin email-sender protocol (in-memory fake + local SMTP sink), cookie/CSRF handling, `/auth/*` endpoints per `API-Foundation-Contract-v1.1.md`, core authz tables (`roles`, `permissions`, `role_permission_grants`, `wedding_role_assignments`, `scoped_role_assignments`, `access_decision_audit`, `audit_events`) + policy evaluator, minimal Next.js auth UI.
- **Exit Criteria (`M2`):** Unverified user blocked from workspace creation; password reset revokes all sessions & increments `credential_version`; CSRF rejected; expired/replayed tokens fail generically; redaction tests pass; Next.js lint/typecheck/build pass.
- **Required Tests:** Unit (hashing, token digest, policy evaluator), PG integration (concurrent token consume, reset vs session create), API security (CSRF, cookies, anti-enumeration, basic throttling), frontend build.
- **Main Risks:** Same-process `mmm_auth_app` residual risk (`UDR-003`); cookie/CSRF misconfiguration; accidental token logging.
- **Complexity:** High.
- **User Approval Required:** **Yes** (local SMTP sink tool if not already chosen in Phase 0).

---

### Phase 4 — Workspaces, Weddings, Memberships & Families (`M3`)
- **Pilot Tier:** Core Pilot.
- **Entry Criteria:** `M2` passed + Phase 3–4 route-to-permission baseline signed off (`UDR-012`).
- **Objective:** Deliver multi-wedding workspace management, atomic setup flows, exact-period membership lifecycles, and family-privacy boundaries.
- **Deliverables:** Workspace/wedding/settings/membership/family endpoints + Next.js Royal Editorial dashboards; atomic `create_workspace_with_owner` & `create_wedding_with_families`; suspend/restore/end workspace membership (blocking active owner); family membership tied to exact `workspace_membership_id`; role & scoped assignment endpoints; redacted read-only audit viewer. *(No ownership-transfer endpoint per `CFM-08`; no family deactivation endpoint per `DFR-03`.)*
- **Exit Criteria (`M3`):** Two-user cross-tenant & cross-family isolation tests pass; active workspace cannot lose its owner; active wedding always has exact 1 active `BRIDE` + 1 active `GROOM` family; **approved `DFR-15` Option C (`ENDED`)** and **`DFR-16` (`SUSPENDED`)** verified (both leave linked `family_memberships` `ACTIVE` with zero termination events and deny effective access; `ENDED` allows rejoin with new `wm2` + separately authorized `fm2` while old rows stay untouched & inaccessible; `SUSPENDED` restores access eligibility on `restore_workspace_membership` with zero new rows created; zero runtime `end_family_membership` path exists).
- **Required Tests:** Two-user IDOR/tenant tests, dual-family isolation, atomic rollback tests, `DFR-15` (`ENDED`) rejoin & `DFR-16` (`SUSPENDED`) restore effective-access concurrency tests, deferred `end_family_membership` denial test, `users.email_verified_at` CHECK across all 5 states, frontend build.
- **Main Risks:** Broad owner reads leaking private family data.
- **Complexity:** Medium–High.
- **User Approval Required:** No (if `UDR-008a`/`008b`/`012` resolved in Phase 0).

---

### Phase 5 — Core Planning: Events, Schedules & Tasks (`M4`)
- **Pilot Tier:** Core Pilot.
- **Entry Criteria:** `M3` passed. *(Phase 6a guest/household schema prep may run **in parallel** with Phase 5 because `households` and `guests` depend only on `M3` weddings/families, not on `events`.)*
- **Objective:** Multi-event configuration, separated internal vs guest-facing schedules, and task management.
- **Deliverables:** Alembic migrations + API + UI for `events`, `event_venues`, `event_versions`, `event_schedule_items`, `event_schedule_versions` (UTC `TIMESTAMPTZ` + IANA timezone), `tasks`, `task_assignments`, `task_status_history`, optimistic concurrency (`version`/`ETag`/`If-Match`).
- **Exit Criteria (`M4`):** Internal schedule edits never alter guest-facing schedules; stale edits return `412`; cross-wedding references fail at both API and DB FK layers.
- **Required Tests:** Composite FK negative tests, timezone/DST/all-day tests, optimistic concurrency, planner/team scoping tests.
- **Main Risks:** Mixing local dates with UTC instants.
- **Complexity:** Medium.
- **User Approval Required:** Low (confirm module composite key inventory).

---

### Phase 6 — Guests, Households, Links/OTP, Hybrid RSVP & Minimal Invitation Outbox (`M5a` / `M5b`)
- **Pilot Tier:** Core Pilot — **split into `6a` (parallel schema prep) and `6b` (event invitations & RSVP)**.
- **Entry Criteria:**
  - **Phase 6a** (`households`, `guests`, `guest_contacts`, `guest_preferences`, `guest_relationships` schema/API prep): **`M3` passed** (safe to prepare in parallel with Phase 5).
  - **Phase 6b** (`event_invitations`, `guest_access_links`, `guest_otp_challenges`, `rsvp_responses`, minimal `outbox_events`): **`M4` passed** (depends on Phase 5 `events`) + `DFR-08` guest/OTP/encryption defaults confirmed.
- **Objective:** Core Indian wedding guest workflow (digital, phone, printed, family representative) + minimal DB outbox solely for sending invitations (no full comms/reporting framework yet).
- **Deliverables:**
  - Migrations + API + UI for `households` (with deferred composite `primary_contact_guest_id` FK), `guests`, `guest_contacts`, `guest_preferences`, `household_contact_delegations`, `guest_relationships`, `guest_access_links`, `guest_otp_challenges`, `guest_sessions`, `event_invitations`, `invitation_deliveries`, `rsvp_responses`, `rsvp_response_history`, `household_rsvp_submissions`.
  - CSV/Excel import (preview → duplicate review → confirm; never auto-sends).
  - Hybrid RSVP (verified adult beats household; offline entry marked distinct from digitally verified; field projection *before* pagination).
  - **Minimal `outbox_events` table + simple Python invitation-sender loop** using Phase 3's local SMTP/mock email function. *(No WhatsApp/SMS adapters, dead-letter UI, or general reporting engine here.)*
- **Exit Criteria:**
  - **`M5a` (Synthetic-Data Pilot):** Full E2E flow passes with **synthetic data only** (register → workspace/wedding → invite member → family scope → event → household/guests → queue invitation → OTP/RSVP → prove cross-family, cross-wedding, and Couple-Admin-summary-only denials).
  - **`M5b` (Controlled Real-Data Pilot):** All `M5b` minimum security & privacy entry criteria in the Milestone Table above are verified and signed off **before** entering any real person's name, phone, email, address, or dietary data.
- **Required Tests:** Adult RSVP precedence, delegation, OTP single-use/expiry/retry/resend, link revocation, small-group suppression, CSV idempotency, composite FK checks, minimal outbox claim-and-send idempotency.
- **Main Risks:** Privacy leaks via unprojected fields/summaries; contact encryption key handling; circular household FK; accidentally loading real guest data before `M5b`.
- **Complexity:** High.
- **User Approval Required:** **Yes** (`DFR-08`: OTP/link TTLs, contact encryption key approach, CSV steps; explicit sign-off before `M5b`).

---

### Phase 7 — Finance, Contributions, Vendors & Basic Catering *(Modular MVP Add-on)*
- **Pilot Tier:** Optional pilot add-on (independent of Phases 8–10).
- **Entry Criteria:** `M5` passed + module DDL/API spec + `DFR-09` thresholds approved.
- **Objective:** Shared vs private family finance with strict SoD approvals, vendor records, and basic catering coordination.
- **Deliverables:** Budgets, shared/private expenses, versioned approvals, `NUMERIC` + ISO 4217 payments/reversals, contributions, private family Financial Approver, vendors/quotations/contracts/milestones, catering menus/estimates/orders (RSVP count ≠ confirmed order).
- **Exit Criteria:** Approval ≠ payment; self-approval blocked across dual roles; Owner cannot override high-value quorum or view private family finance; RSVP estimate never auto-confirms catering order.
- **Required Tests:** Quorum/SoD, material-change invalidation, split-expense check, `NUMERIC` rounding, payment reversal immutability, private finance denials.
- **Main Risks:** Float money math (forbidden); approval bypass; private finance leaks.
- **Complexity:** High.
- **User Approval Required:** **Yes** (`DFR-09`, module DDL/API).

---

### Phase 8 — Wedding Website & Local Media *(Modular MVP Add-on)*
- **Pilot Tier:** Optional pilot add-on (independent of Phases 7, 9, 10).
- **Entry Criteria:** `M5` passed + `DFR-10` quotas & moderation rules approved.
- **Objective:** Curated public/private wedding websites, private guest portal, external livestream link config, and private media storage using **local filesystem directly in dev** (no premature S3 SDK before prod host is chosen).
- **Deliverables:** `wedding_websites`, `website_templates`, `website_pages`, `website_page_versions`, `website_publications`, `livestream_configuration`, `media_assets`, `media_collections`, `media_access_logs`, `media_deletion_jobs`; MIME/content/size validation, EXIF strip for public derivatives, short-lived signed download endpoints.
- **Exit Criteria:** Private event details never appear publicly; private guest pages are `noindex` & session-gated; spoofed/oversize/path-traversal uploads rejected; deletion checks references.
- **Required Tests:** Public vs private publish isolation, signed-URL expiry/revocation, upload security, orphan cleanup.
- **Main Risks:** Stored XSS (mitigate: curated templates only); private photo leakage.
- **Complexity:** Medium–High.
- **User Approval Required:** **Yes** (`DFR-10`: quotas, moderation policy).

---

### Phase 9 — Full Communications, Announcements, Hardened Worker & Exports *(Modular MVP Add-on)*
- **Pilot Tier:** Optional pilot add-on.
- **Entry Criteria:** `M5` passed (uses **Phase 6's minimal `outbox_events` table** — does **not** depend on Phases 7 or 8 for core comms/announcements; finance/media export templates activate only after Phases 7/8 exist) + provider/budget sign-off (`DFR-11`) when moving beyond local SMTP/mock.
- **Objective:** Upgrade Phase 6's minimal invitation sender into reliable background processing, consent-aware announcements with approval quorum, reminder scheduling, and privacy-safe exports.
- **Deliverables:** `job_attempts`, `job_dead_letters`, leasing/backoff (max 2 transient retries), manual replay; `communication_consents`/`_history`, `announcements`, `announcement_versions`, `announcement_approvals`, `provider_webhook_events`; `export_requests`, `export_download_logs`. *(Add real Email/WhatsApp Business/SMS provider code **only** when a provider & budget are selected.)*
- **Exit Criteria:** Provider acceptance never marks `Delivered`; workers recheck tenant/consent at send time; sender cannot self-approve announcements; exports enforce identical visibility & field rules as interactive APIs.
- **Required Tests:** Concurrent worker claiming, crash/lease recovery, duplicate-send idempotency, dead-letter/replay, consent opt-out blocking, export privacy/audit.
- **Main Risks:** Double-sending on provider timeout; private contact leakage in exports.
- **Complexity:** Medium–High.
- **User Approval Required:** **Yes** (only when selecting paid external providers/budgets).

---

### Phase 10 — Wedding-Day Operations: QR Check-in, Offline Fallback & Incidents *(Modular MVP Add-on)*
- **Pilot Tier:** Optional pilot add-on (needed for live wedding-day use).
- **Entry Criteria:** `M4` and `M5` passed + `DFR-12` timers/walk-in/offline disposal rules approved.
- **Objective:** Event-scoped QR check-in + manual lookup + walk-in approval, manual offline reconciliation, and incident escalation.
- **Deliverables:** `event_guest_eligibility`, `guest_checkin_passes` (opaque token hash, no PII), `checkin_events`, `checkin_corrections`, `checkin_staff_assignments` (temp, revocable), `offline_checkin_batches`/`_entries`, `checkin_reconciliation_events`, `incidents`, `incident_updates`, `incident_escalation_events`.
- **Exit Criteria:** Event A pass rejected at Event B; duplicate scans idempotent; re-entry doesn't inflate unique count; Check-in Staff cannot approve walk-ins or view private notes/finance; offline reconciliation preserves originals & flags conflicts.
- **Required Tests:** Cross-event scan denial, concurrent duplicate check-in, re-entry math, walk-in self-approval ban, offline conflict reconciliation, incident escalation & restricted fields.
- **Main Risks:** Event-day outages; temporary guest-list retention leak on staff devices.
- **Complexity:** High.
- **User Approval Required:** **Yes** (`DFR-12`).

---

### Phase 11 — Security Hardening, Legal/Privacy & Public Production Deployment
- **Pilot Tier:** Required before **public/commercial production** (not required for a synthetic/controlled local pilot).
- **Entry Criteria:** Selected MVP scope phases complete + `DFR-06` (legal/DPDP/retention) and `DFR-13` (hosting, budget, RPO/RTO, domain) approved.
- **Objective:** Production readiness, tested backup restores, privacy/erasure workflows, performance verification, and chosen hosting deployment (add S3-compatible storage client here if prod host uses S3).
- **Deliverables:** Data export/anonymisation/deletion workflows, full automated permission-matrix security suite, load tests (`EXPLAIN ANALYZE`), production runbook (TLS, managed PG, backups + restore drill, secret manager, log redaction, OpenAPI lock-down), commercial-use check on hosting tiers, pilot simulation sign-off.
- **Exit Criteria:** Zero cross-tenant/authz failures; verified restore drill; legal retention/privacy sign-off; load tests meet agreed SLOs.
- **Required Tests:** Full regression, security checklist (CSRF/IDOR/escalation/uploads/rate limits), backup restore drill, pilot simulation.
- **Main Risks:** Free-tier commercial-use violations; unverified restores; undefined legal retention.
- **Complexity:** High.
- **User Approval Required:** **Yes** (budget, hosting, legal/DPDP, launch sign-off).

---

### Phase 12 — Post-MVP Extensions (Deferred)
- **Pilot Tier:** Post-MVP.
- **Entry Criteria:** Phase 11 live MVP + explicit feature/budget approval.
- **Scope:** React Native + Expo mobile app (existing `/api/v1` + `user_refresh_tokens`), AI Coordinator (opt-in, advisory-only, budgeted), ownership-transfer acceptance & recovery (`DFR-01`), family deactivation (`DFR-03`), Decision Room, Vision Board, Travel & Accommodation, embedded livestream, Memories/Moments Studio, offline QR sync, advanced catering/planner CRM, multilingual support, optional PostgreSQL RLS (`DFR-05`).
- **Exit Criteria:** Defined per selected release feature.
- **Complexity:** High (multi-release).
- **User Approval Required:** **Yes** (per feature & budget).

---

## Smallest Sensible Next Task

Review the four drafted specifications and grant **explicit authorization to begin Phase 2** (local synthetic-data PostgreSQL 18.7 bootstrap on port `5434`, `MMM_AUTH_DB_*` config, SQLAlchemy models, Alembic foundation revisions `0001`–`0002`, and `M1` proof tests on a disposable DB). All Phase 0 foundation decisions — including all 13 `UDR-012` sub-decisions — are **approved**; `UDR-003` remains explicitly **UNRESOLVED** for real-data pilot (`M5b`) and public production (Phase 11).
