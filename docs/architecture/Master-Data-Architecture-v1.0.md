# Make My Marriage — Master Data Architecture v1.0

**Prepared:** 2026-12-29  
**Status:** **PROPOSED CANONICAL ARCHITECTURE — NOT APPROVED FOR IMPLEMENTATION** *(except where explicitly labeled `APPROVED [0001/0002]` from `PDD v1.0` and Tier 1 decisions)*.  
**Purpose:** Single canonical Product-to-Database Architecture reconciling all 10 source documents without copying superseded schemas directly.  
**Target Stack:** Next.js / React / TypeScript · Python / FastAPI / Pydantic 2 · SQLAlchemy 2.x · Alembic (sole DDL authority) · PostgreSQL `18.7` (`127.0.0.1:5434`, native Windows, no Docker, PG 14 & 19 untouched) · Local FS (dev) / Private AWS S3 (cloud) · Optional Redis (not required for MVP foundation).

---

## 1. Reconciled Source Baseline & Authority

| Source Document | Version / Role | Authority Applied Here | Superseded Aspects Excluded |
|---|---|---|---|
| Tier 1 User Decisions (`Register v1.0`) | Approved (`CFM-01`–`14`, `UDR-001`–`012`, `DFR-15`/`16`) | Highest precedence | Docker, 4/5-role DB models, `SET LOCAL` actor GUC, `pgcrypto`, ownership transfer, `end_family_membership` |
| `PRD v1.2` | Product baseline (52 pp.) | Product scope, MVP/R2/R3/Future, business & privacy rules | 1:1 `"wedding workspace"` phrasing (`CFM-05`), 7-role list in `§7.1` |
| `HLD v1.3` (12 pp.) & `SDD v1.3` (43 pp.) | System architecture | Modular monolith, async outbox, media/AI/ops boundaries | Docker, `SDD §25` diagram anomalies (Next.js→PG), non-canonical delivery labels |
| `Database Design v0.5` | Logical domain baseline (153 entities, 50 pp.) | Full domain coverage (Phases 5–12) | Mixed `invitation_status` (`§8.3`), Accommodation in Ph7 (now R2 per PRD), custom domains in MVP |
| `Physical Database Design v0.3` | Early core table draft (54 tables, 51 pp.) | Reference for core column semantics & Mermaid baseline | Missing `UNIQUE`/`wedding_id`/composite FKs, dangling `events.venue_id`, polymorphic refs, 4-role assumptions |
| `Physical Database Design v1.0` | **Approved foundation (`0001`–`0002`, 15 tables)** | Exact deployed target for foundation slice | N/A — authoritative for `0001`–`0002` |
| `API Foundation Contract v1.1` | Approved Ph3–4 web cookie contract | `/api/v1` envelopes, CSRF, cookies, `401/403/404/409/412` | `API v1.0` `ownership-transfer`, `{session_id}` logout body, prose/2-seg perms |
| `Permission Catalogue v1.1` | Approved Ph3–4 role/permission matrix | 10 roles, 3-seg `module.resource.action`, deny-by-default | `RPM v1.1 §8` 9-col omission, `PC v1.0` duplicate `finance.report.export` & 2-seg codes |
| `Implementation Roadmap v1.0` | Canonical phase sequencing (`Ph0`–`Ph12`) | `M1`–`M5b` gates, modular add-ons | Competing 7/9/10/13-phase numberings in PDFs |

> **Governance rule:** Decisions marked **`PENDING`** in [Architecture-Decisions-and-Tradeoffs-v1.0.md](file:///c:/Make_My_Marriage/make-my-marriage/docs/architecture/Architecture-Decisions-and-Tradeoffs-v1.0.md) (`ARCH-DEC-01` through `ARCH-DEC-10`) are **proposals only** and must not be implemented until explicitly approved.

---

## 2. Architectural Principles & Non-Negotiable Data Invariants

1. **Tenant anchor hierarchy:** `workspaces (id)` → `weddings (workspace_id, id)` → `families (wedding_id, id)` → domain tables. Every wedding-scoped child table carries `workspace_id` + `wedding_id` with composite `FOREIGN KEY (workspace_id, wedding_id) REFERENCES mmm.weddings (workspace_id, id) ON DELETE RESTRICT`. Family-scoped tables additionally carry `family_id` with `FOREIGN KEY (wedding_id, family_id) REFERENCES mmm.families (wedding_id, id) ON DELETE RESTRICT` *(verified: `mmm.families` has no `workspace_id` column; transitivity guarantees workspace consistency)*.
2. **Database security boundary (`UDR-001`, `UDR-004`):** Seven DB roles (`mmm_schema_owner`, `mmm_migrator`, `mmm_app`, `mmm_auth_app`, `mmm_operation_executor`, `mmm_auth_executor`, `mmm_history_writer`). Runtime roles have **zero direct table DML** and call `SECURITY DEFINER` functions with `SET search_path = pg_catalog, mmm, pg_temp`. Business identity is derived solely from `session_digest` (`BYTEA(32)` SHA-256).
3. **Key & column standards:** Server-side `gen_random_uuid()` UUID PKs; `TIMESTAMPTZ` UTC only + IANA timezone string for rendering; `clock_timestamp()` inside lock-protected checks; `VARCHAR + CHECK` instead of native PostgreSQL `ENUM`; `NUMERIC(14,2)` + ISO 4217 `CHAR(3)` currency (never float); `BYTEA(32)` for SHA-256 digests; `ON DELETE RESTRICT` on all critical FKs (no cascade deletes across history/financial/audit records); `version INTEGER NOT NULL DEFAULT 1` on optimistic-concurrency mutable records (`ETag`/`If-Match` → `412`).
4. **No file bytes or secrets in PostgreSQL:** Raw passwords, session tokens, OTPs, invitation tokens, AWS credentials, and binary file bytes are **never** stored in PostgreSQL.
5. **Typed foreign keys over polymorphic references:** Replace every untyped `(resource_type, resource_id)` link from `PDD v0.3` with explicit typed nullable columns + `CHECK (num_nonnulls(...) = 1)` + real composite tenant FKs wherever relational integrity matters.
6. **Separation of concerns across lifecycles:**
   - Invitation delivery status ≠ RSVP status ≠ attendance/check-in status.
   - Budget allocation ≠ approval ≠ commitment ≠ payment ≠ refund.
   - RSVP quantity estimate ≠ confirmed catering order.
   - Soft deletion (`deleted_at`) ≠ privacy erasure/anonymisation.
   - Workspace membership status (`ACTIVE`/`SUSPENDED`/`ENDED`) ≠ family membership row status (`DFR-15`/`DFR-16` effective-access predicate).
   - PostgreSQL is the sole authoritative source of truth; object storage holds blobs; optional Redis holds only disposable ephemeral data.

---

## 3. Unified Logical Entity Catalogue (Canonical Target Model)

> Counts distinguish **15 approved foundation tables (`0001`–`0002`)** from **proposed Phase 3–12 tables** and **retired/consolidated duplicates**.

### 3.1 Approved Foundation (`0001`–`0002`, 15 Tables — Already Coded, Offline-Verified, Unapplied to PG 18.7)
| Domain | Canonical Table | Migration | PK / Tenant Anchor | Status |
|---|---|---|---|---|
| Identity & Auth | `users`, `user_sessions`, `email_verification_challenges`, `password_reset_challenges` | `0001` | `id` (global) | **APPROVED (`PDD v1.0`)** |
| Workspace & Ownership | `workspaces`, `workspace_memberships`, `workspace_ownership_history`, `workspace_membership_events` | `0002` | `workspace_id` | **APPROVED (`PDD v1.0`)** |
| Wedding & Family | `weddings`, `wedding_settings`, `families`, `family_memberships`, `family_membership_events`, `family_lifecycle_history` | `0002` | `(workspace_id, wedding_id)` / `(wedding_id, family_id)` | **APPROVED (`PDD v1.0`)** |
| Operation Context | `operation_contexts` | `0002` | `context_id` (ephemeral tx-local) | **APPROVED (`PDD v1.0`)** |

### 3.2 Proposed Phase 3–11 MVP & Core Operational Tables (Canonical Names)
| Phase | Rev | Domain | Canonical Tables | Key Consolidation / Fix vs PDFs |
|---|---|---|---|---|
| **Ph3** | `0003` | AuthZ & Audit | `roles`, `permissions`, `role_permission_grants`, `wedding_role_assignments`, `scoped_role_assignments`, `role_assignment_scopes` *(typed cols — `ARCH-DEC-07`)*, `role_assignment_delegations`, `delegation_permissions`, `access_decision_audit`, `audit_events`, `authentication_events` | Retires polymorphic `wedding_resources` (`ARCH-DEC-07`) & duplicate `sensitive_access_events` (`ARCH-DEC-06`); adds `authentication_events` (`DB v0.5`); adds `wedding_id` to scopes |
| **Ph4** | `0004` | Lifecycle, Idempotency & Planner | `idempotency_records`, `workspace_invitations`, `wedding_status_history`, `access_reviews`, `access_review_items`, `planner_organisations`, `planner_team_members`, `planner_assignments` *(pending `ARCH-DEC-02`/`03`)* | Pulls `idempotency_records` to Ph4 (`API v1.1`); fills missing `MembershipInvitation` (`SDD §8.4`); adds MVP Planner org/team/assignments (`PRD §25`) |
| **Ph5** | `0005` | Events, Venues, Schedules, Tasks & Basic Media | `venues`, `events` (+ full `DB v0.5 §9.2` cols), `event_versions`, `event_schedule_items`, `event_schedule_versions`, `event_change_history`, `tasks`, `task_assignments`, `task_dependencies`, `task_comments`, `task_status_history`, `checklist_templates`, `checklist_template_items`, **`media_assets` (minimal MVP attachment core)**, `task_attachments` | Fixes dangling `events.venue_id`; splits internal vs guest-facing schedules; adds `task_dependencies` & planner `checklist_templates` (`PRD §25.5`); introduces shared `media_assets` (`ARCH-DEC-04`) |
| **Ph6a** | `0006` | Guests & Households | `households`, `household_memberships`, `guests`, `guest_contacts`, `guest_preferences`, `guest_relationships`, `household_contact_delegations`, `guest_change_requests`, `guest_import_batches`, `guest_import_rows`, `guest_duplicate_review_items` | Preserves transfer history (`household_memberships`); adds `wedding_id` to delegations; defers `households.primary_contact_guest_id` FK; consolidates 3 v0.5 delegation tables |
| **Ph6b** | `0007` | Invitations, Guest Access, RSVP & Min Outbox | `event_invitations`, `invitation_versions`, `invitation_deliveries` *(incl. physical/phone cols)*, `invitation_delivery_events`, `invitation_revocations`, `guest_access_links`, `guest_otp_challenges`, `guest_sessions`, `guest_access_events`, `rsvp_responses`, `rsvp_response_history`, `household_rsvp_submissions`, `household_rsvp_submission_items`, `outbox_events` (min) | Separates invitation vs RSVP states; adds `UNIQUE(invitation_id)`; adds `wedding_id`/`household_id` to submission items; removes ambiguous `access_contexts` table (derived state on redeem) |
| **Ph7** | `0008` | Finance, Payments, Vendors & Basic Catering | `budget_categories`, `budgets`, `budget_allocations`, `expenses`, `expense_versions`, `expense_commitments`, `financial_approver_assignments`, `financial_documents`, `family_contributions`, `contribution_history`, `payments`, `payment_reversals`, `vendors`, `vendor_categories`, `vendor_contacts`, `wedding_vendor_assignments`, `vendor_quotations`, `vendor_contracts`, `vendor_payment_milestones`, `vendor_documents`, `catering_plans`, `catering_meal_categories`, `catering_menus`, `catering_menu_items`, `catering_guest_requirements`, `catering_quantity_estimates`, `catering_orders`, `catering_order_versions`, **+ approval table(s) per `ARCH-DEC-01`** | Links `financial_documents`/`vendor_documents` → `media_assets`; adds `wedding_approval_thresholds` (or column on `wedding_settings`); links `vendor_payment_milestones → expenses → payments`; enforces *RSVP estimate ≠ confirmed order* |
| **Ph8** | `0009` | Website, Guest Portal & Full Media | `website_templates`, `wedding_websites`, `website_pages`, `website_page_versions`, `website_publications`, `website_publication_events`, `website_assets`, `livestream_configuration`, `media_asset_versions`, `media_collections`, `media_collection_items`, `media_upload_reservations`, `media_processing_jobs`, `media_moderation_reviews`, `media_access_logs`, `media_deletion_jobs`, `media_storage_usage` | Adds missing `website_publication_events` join table; defers `website_domain_settings` (custom domains deferred); defers R2 guest-upload batches/policies |
| **Ph9** | `0010` | Notifications, Consent, Announcements & Exports | `communication_consents`, `communication_consent_history`, `communication_templates`, `announcements`, `announcement_versions`, `announcement_recipients`, `message_dispatches`, `message_delivery_attempts`, `provider_webhook_events`, `background_jobs`, `job_attempts`, `job_dead_letters`, `integration_accounts`, `data_export_requests`, `export_download_logs` *(+ `announcement_approvals` or generic per `ARCH-DEC-01`)* | Upgrades `background_jobs` w/ 8 lease/retry cols; adds consent FK gating sends; adds `export_download_logs`; unifies canonical delivery-state enum (`ARCH-DEC-08`) |
| **Ph10** | `0011` | Wedding-Day Check-In & Incidents | `event_guest_eligibility`, `guest_checkin_passes`, `checkin_events`, `checkin_corrections`, `checkin_staff_assignments`, `walk_in_requests`, `offline_checkin_batches`, `offline_checkin_entries`, `checkin_reconciliation_events`, `incidents`, `incident_assignments`, `incident_updates`, `incident_escalation_events`, `incident_attachments` | Adds missing `walk_in_requests`; adds escalation config + offline temp-copy disposal confirmation; links `incident_attachments → media_assets` |
| **Ph11** | `0012` | Privacy/DPDP, Retention & Support | `retention_policies`, `legal_holds`, `data_deletion_requests`, `privacy_request_actions`, `support_requests`, `support_dispute_events`, `emergency_access_grants` | Covers `PRD §27.5–27.7`, `§28`, `§30` MVP/launch governance gaps |
| **Ph12** | Later | Post-MVP / R2 / R3 / Future | Mobile (`user_refresh_tokens`, `user_devices`), MFA (`mfa_methods`, `mfa_challenges`), `ownership_transfer_requests` (`DFR-01`), `family_transfer_requests`, Family Decision Room (`R2`), Vision Board (`R2`), Travel & Accommodation (`R2`), Gallery Guest Uploads (`R2`), Embedded Livestream (`R2`), Offline QR (`R3`), Moments Studio/Storybook (`R3`), `music_cue_sheets`, AI Coordinator logs (`Future`), Rishta Connect (`Experimental`), i18n translations | Strictly out of MVP DDL; designed per approved feature release |

### 3.3 Retired, Consolidated & Deferred Entities (Eliminating Redundancy)
| Source Entity | Action | Canonical Replacement / Reason |
|---|---|---|
| `DB v0.5` `user_credentials`, `workspace_members`, `family_groups`, `family_members`, `role_permissions`, `member_role_assignments`, `resource_permissions`, `permission_policy_versions`, `event_rsvps`, `invitation_delivery_attempts` | **Consolidated / Renamed** | Covered by `users` (`0001`), `workspace_memberships`, `families`, `family_memberships`, `role_permission_grants`, `wedding_role_assignments`/`scoped_role_assignments`, `access_policies`, `rsvp_responses`, `invitation_deliveries` |
| `DB v0.5` `guest_access_delegations`, `guest_delegations`, `rsvp_delegations` | **Consolidated** | Single typed `household_contact_delegations` (`Ph6a`) |
| `DB v0.5` `sensitive_access_events` | **Consolidated (proposal)** | Merged into `access_decision_audit` + `audit_events` (`ARCH-DEC-06`) |
| `DB v0.5` `guest_membership_change_history` | **Consolidated** | `household_memberships` preserves period history (`joined_at`/`ended_at`) + `audit_events` |
| `DB v0.5` `permission_change_history` | **Consolidated** | Append-only `audit_events` (`PERMISSION_*`/`ROLE_*` types) |
| `DB v0.5` `invitation_recipients` | **Redundant** | `event_invitations` is already `(event_id, guest_id)` (`UNIQUE`) |
| `DB v0.5` `wedding_members` | **Redundant** | Replaced by `wedding_role_assignments` + `scoped_role_assignments` + `family_memberships` |
| `DB v0.5` `activity_feed` | **Deferred / View** | Derived read model / query over `audit_events` & task/event events — no duplicate write table needed for MVP |
| `DB v0.5` `website_domain_settings` | **Deferred (Ph12)** | Custom domain hosting explicitly deferred (`PRD §34`) |
| `PDD v0.3` `wedding_resources` | **Retire proposed (`ARCH-DEC-07`)** | Replaced by typed composite FK columns on `role_assignment_scopes` |
| `PDD v0.3` `user_emails`, `user_phones`, `user_auth_methods` | **Deferred until multi-email/IdP/phone** | MVP uses `users.email`/`normalized_email`/`password_hash` (`0001` approved) |
| `PDD v0.3` `account_recovery_challenges` | **Superseded (`0001`)** | Split into `email_verification_challenges` + `password_reset_challenges` |
| `PDD v0.3` `wedding_settings.timezone` | **Known minor mirror in `0002`** | Keep `weddings.timezone` as canonical source of truth in app code; drop mirror only in a future reviewed cleanup |

---

## 4. Complete Cross-Module Entity Relationship Diagram (Mermaid)

*(Covers the entire MVP canonical model — replacing `PDD v0.3`'s 30-entity diagram that omitted 24 tables and missing edges.)*

```mermaid
erDiagram
    %% === FOUNDATION (0001-0002, APPROVED) ===
    USERS ||--o{ USER_SESSIONS : "holds"
    USERS ||--o{ EMAIL_VERIFICATION_CHALLENGES : "verifies"
    USERS ||--o{ PASSWORD_RESET_CHALLENGES : "resets"
    USERS ||--o{ WORKSPACE_MEMBERSHIPS : "joins"
    WORKSPACES ||--o{ WORKSPACE_MEMBERSHIPS : "contains"
    WORKSPACES ||--o| WORKSPACE_MEMBERSHIPS : "current_owner (deferred)"
    WORKSPACES ||--o{ WORKSPACE_OWNERSHIP_HISTORY : "tracks"
    WORKSPACE_MEMBERSHIPS ||--o{ WORKSPACE_MEMBERSHIP_EVENTS : "logs"
    WORKSPACES ||--o{ WEDDINGS : "owns"
    WEDDINGS ||--|| WEDDING_SETTINGS : "configures"
    WEDDINGS ||--o{ FAMILIES : "has BRIDE/GROOM"
    FAMILIES ||--o{ FAMILY_MEMBERSHIPS : "contains"
    WORKSPACE_MEMBERSHIPS ||--o{ FAMILY_MEMBERSHIPS : "exact period FK"
    FAMILY_MEMBERSHIPS ||--o{ FAMILY_MEMBERSHIP_EVENTS : "logs"
    FAMILIES ||--o{ FAMILY_LIFECYCLE_HISTORY : "logs"
    USERS ||--o{ OPERATION_CONTEXTS : "actor"

    %% === PHASE 3-4: AUTHZ, AUDIT, PLANNER (PROPOSED) ===
    ROLES ||--o{ ROLE_PERMISSION_GRANTS : "grants"
    PERMISSIONS ||--o{ ROLE_PERMISSION_GRANTS : "mapped"
    WEDDINGS ||--o{ WEDDING_ROLE_ASSIGNMENTS : "assigns"
    ROLES ||--o{ WEDDING_ROLE_ASSIGNMENTS : "role"
    USERS ||--o{ WEDDING_ROLE_ASSIGNMENTS : "assignee"
    WEDDINGS ||--o{ SCOPED_ROLE_ASSIGNMENTS : "scopes"
    SCOPED_ROLE_ASSIGNMENTS ||--o{ ROLE_ASSIGNMENT_SCOPES : "typed targets"
    WEDDINGS ||--o{ AUDIT_EVENTS : "records"
    WEDDINGS ||--o{ ACCESS_DECISION_AUDIT : "authz log"
    WORKSPACES ||--o{ WORKSPACE_INVITATIONS : "pending"
    PLANNER_ORGANISATIONS ||--o{ PLANNER_TEAM_MEMBERS : "employs"
    PLANNER_ORGANISATIONS ||--o{ PLANNER_ASSIGNMENTS : "assigned"
    WEDDINGS ||--o{ PLANNER_ASSIGNMENTS : "client wedding"

    %% === PHASE 5: EVENTS, VENUES, SCHEDULES, TASKS, MEDIA CORE ===
    WEDDINGS ||--o{ VENUES : "defines"
    WEDDINGS ||--o{ EVENTS : "hosts"
    VENUES ||--o{ EVENTS : "located at"
    EVENTS ||--o{ EVENT_VERSIONS : "snapshots"
    EVENTS ||--o{ EVENT_SCHEDULE_ITEMS : "schedules (internal/guest)"
    EVENTS ||--o{ EVENT_SCHEDULE_VERSIONS : "published"
    WEDDINGS ||--o{ TASKS : "tracks"
    EVENTS ||--o{ TASKS : "optional link"
    TASKS ||--o{ TASK_ASSIGNMENTS : "assigned"
    TASKS ||--o{ TASK_DEPENDENCIES : "depends on"
    TASKS ||--o{ TASK_STATUS_HISTORY : "logs"
    TASKS ||--o{ TASK_ATTACHMENTS : "attaches"
    MEDIA_ASSETS ||--o{ TASK_ATTACHMENTS : "file ref"

    %% === PHASE 6a-6b: GUESTS, HOUSEHOLDS, INVITATIONS, RSVP ===
    WEDDINGS ||--o{ HOUSEHOLDS : "groups"
    HOUSEHOLDS ||--o{ HOUSEHOLD_MEMBERSHIPS : "period"
    GUESTS ||--o{ HOUSEHOLD_MEMBERSHIPS : "history"
    HOUSEHOLDS ||--o| GUESTS : "primary_contact (deferred)"
    GUESTS ||--o{ GUEST_CONTACTS : "encrypted"
    GUESTS ||--o{ GUEST_PREFERENCES : "diet/allergy"
    GUESTS ||--o{ GUEST_RELATIONSHIPS : "guardian/spouse"
    HOUSEHOLDS ||--o{ HOUSEHOLD_CONTACT_DELEGATIONS : "delegates"
    EVENTS ||--o{ EVENT_INVITATIONS : "invites"
    GUESTS ||--o{ EVENT_INVITATIONS : "receives"
    EVENT_INVITATIONS ||--o{ INVITATION_VERSIONS : "revises"
    EVENT_INVITATIONS ||--o{ INVITATION_DELIVERIES : "dispatches"
    EVENT_INVITATIONS ||--o| RSVP_RESPONSES : "current"
    RSVP_RESPONSES ||--o{ RSVP_RESPONSE_HISTORY : "logs"
    HOUSEHOLDS ||--o{ HOUSEHOLD_RSVP_SUBMISSIONS : "submits"
    HOUSEHOLD_RSVP_SUBMISSIONS ||--o{ HOUSEHOLD_RSVP_SUBMISSION_ITEMS : "items"
    GUEST_ACCESS_LINKS ||--o{ GUEST_OTP_CHALLENGES : "verifies"
    GUEST_ACCESS_LINKS ||--o{ GUEST_SESSIONS : "creates"
    WEDDINGS ||--o{ OUTBOX_EVENTS : "queues"

    %% === PHASE 7: FINANCE, PAYMENTS, VENDORS, CATERING ===
    WEDDINGS ||--o{ BUDGETS : "plans"
    BUDGETS ||--o{ BUDGET_ALLOCATIONS : "allocates"
    WEDDINGS ||--o{ EXPENSES : "incurs"
    FAMILIES ||--o{ EXPENSES : "private optional"
    EXPENSES ||--o{ EXPENSE_VERSIONS : "revises"
    EXPENSES ||--o{ EXPENSE_COMMITMENTS : "commits"
    EXPENSE_COMMITMENTS ||--o{ PAYMENTS : "pays"
    PAYMENTS ||--o{ PAYMENT_REVERSALS : "reverses"
    FAMILIES ||--o{ FAMILY_CONTRIBUTIONS : "pledges"
    FAMILIES ||--o{ FINANCIAL_APPROVER_ASSIGNMENTS : "nominates"
    WEDDINGS ||--o{ WEDDING_VENDOR_ASSIGNMENTS : "engages"
    VENDORS ||--o{ WEDDING_VENDOR_ASSIGNMENTS : "serves"
    WEDDING_VENDOR_ASSIGNMENTS ||--o{ VENDOR_QUOTATIONS : "quotes"
    VENDOR_QUOTATIONS ||--o{ VENDOR_CONTRACTS : "books"
    VENDOR_CONTRACTS ||--o{ VENDOR_PAYMENT_MILESTONES : "milestones"
    EVENTS ||--o{ CATERING_PLANS : "plans"
    CATERING_PLANS ||--o{ CATERING_QUANTITY_ESTIMATES : "RSVP est"
    CATERING_PLANS ||--o{ CATERING_ORDERS : "confirmed order"

    %% === PHASE 8: WEBSITE & MEDIA ===
    WEDDINGS ||--o| WEDDING_WEBSITES : "publishes"
    WEDDING_WEBSITES ||--o{ WEBSITE_PAGES : "pages"
    WEBSITE_PAGES ||--o{ WEBSITE_PAGE_VERSIONS : "versions"
    WEDDING_WEBSITES ||--o{ WEBSITE_PUBLICATIONS : "snapshots"
    WEBSITE_PUBLICATIONS ||--o{ WEBSITE_PUBLICATION_EVENTS : "public/private"
    EVENTS ||--o{ WEBSITE_PUBLICATION_EVENTS : "featured"
    WEDDINGS ||--o{ MEDIA_ASSETS : "owns"
    MEDIA_ASSETS ||--o{ MEDIA_ASSET_VERSIONS : "derivatives"
    MEDIA_COLLECTIONS ||--o{ MEDIA_COLLECTION_ITEMS : "groups"
    MEDIA_ASSETS ||--o{ MEDIA_COLLECTION_ITEMS : "included"
    MEDIA_ASSETS ||--o{ MEDIA_ACCESS_LOGS : "signed URL audit"

    %% === PHASE 9: COMMS, CONSENT, EXPORTS ===
    GUESTS ||--o{ COMMUNICATION_CONSENTS : "channel+purpose"
    COMMUNICATION_CONSENTS ||--o{ COMMUNICATION_CONSENT_HISTORY : "logs"
    COMMUNICATION_CONSENTS ||--o{ MESSAGE_DISPATCHES : "gates"
    WEDDINGS ||--o{ ANNOUNCEMENTS : "broadcasts"
    ANNOUNCEMENTS ||--o{ ANNOUNCEMENT_VERSIONS : "revises"
    MESSAGE_DISPATCHES ||--o{ MESSAGE_DELIVERY_ATTEMPTS : "retries"
    WEDDINGS ||--o{ DATA_EXPORT_REQUESTS : "exports"
    DATA_EXPORT_REQUESTS ||--o{ EXPORT_DOWNLOAD_LOGS : "logs"

    %% === PHASE 10-11: CHECK-IN, INCIDENTS, PRIVACY, SUPPORT ===
    EVENT_INVITATIONS ||--o| EVENT_GUEST_ELIGIBILITY : "enables"
    WALK_IN_REQUESTS ||--o| EVENT_GUEST_ELIGIBILITY : "approved"
    EVENT_GUEST_ELIGIBILITY ||--o{ GUEST_CHECKIN_PASSES : "issues QR"
    GUEST_CHECKIN_PASSES ||--o{ CHECKIN_EVENTS : "scans"
    CHECKIN_EVENTS ||--o{ CHECKIN_CORRECTIONS : "corrects"
    OFFLINE_CHECKIN_BATCHES ||--o{ OFFLINE_CHECKIN_ENTRIES : "records"
    OFFLINE_CHECKIN_ENTRIES ||--o{ CHECKIN_RECONCILIATION_EVENTS : "reconciles"
    EVENTS ||--o{ INCIDENTS : "reports"
    INCIDENTS ||--o{ INCIDENT_ASSIGNMENTS : "owns/escalates"
    INCIDENTS ||--o{ INCIDENT_UPDATES : "updates"
    INCIDENTS ||--o{ INCIDENT_ESCALATION_EVENTS : "timers"
    MEDIA_ASSETS ||--o{ INCIDENT_ATTACHMENTS : "file ref"
```

---

## 5. Audit Summary: Gaps Fixed in This Canonical Model

1. **Missing MVP entities added:** `workspace_invitations`, `wedding_status_history`, `authentication_events`, `planner_organisations`/`planner_team_members`/`planner_assignments`, `venues`, `task_dependencies`, `checklist_templates`, `invitation_versions`, `website_publication_events`, `export_download_logs`, `walk_in_requests`, `retention_policies`, `legal_holds`, `support_requests`, `support_dispute_events`, `emergency_access_grants`.
2. **All polymorphic FKs targeted for retirement:** `role_assignment_scopes` (`ARCH-DEC-07`), `family_resource_access`, `role_assignment_delegations.source_assignment_id`, `access_review_items.assignment_id`, `media_assets` attachment links (explicit typed join tables: `task_attachments`, `financial_documents`, `vendor_documents`, `incident_attachments`, `website_assets`).
3. **All missing composite tenant keys fixed** in Phases 3–11 specs (`workspace_id`, `wedding_id`, `family_id`, `household_id` carried explicitly with `ON DELETE RESTRICT` composite FKs).
4. **All lifecycle gaps addressed:** Wedding status history + reschedule review (`Ph4`), household transfer periods (`Ph6a`), invitation revisions + revocations (`Ph6b`), consent gating on deliveries (`Ph9`), offline check-in reconciliation + disposal confirmation (`Ph10`), and retention/legal holds (`Ph11`).
