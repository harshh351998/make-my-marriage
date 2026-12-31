# Phase 10–12 Physical Database Specification v1.0 — Operations, Privacy, Support & Future Boundaries (`0011`–`0012+`)

**Prepared:** 2026-12-29  
**Status:** **PROPOSED — NOT APPROVED FOR IMPLEMENTATION.**  
**Revisions:** `0011_checkin_incidents` (Phase 10) · `0012_privacy_support` (Phase 11) · Phase 12 R2/R3/Future boundary only (no premature DDL!).  
**Pending Decisions:** `DFR-12` (incident escalation timers, walk-in policy, offline disposal), `DFR-06` (DPDP/retention/`PENDING_EMAIL` purge), `ARCH-DEC-10` (support & break-glass access), `UDR-003` (prod auth boundary), `DFR-01`/`03`/`04`/`05`/`07`/`13`.

---

## 1. Phase 10 — Wedding-Day Check-In & Incidents (`0011_checkin_incidents`, 14 Tables)

### 1.1 Eligibility, QR Passes & Attendance (5 Tables)
- **`mmm.event_guest_eligibility`:** `id PK`, `workspace_id`, `wedding_id`, `event_id` (`FK (wedding_id, event_id)`), `guest_id` (`FK (wedding_id, guest_id)`), `invitation_id UUID NULL` (`FK (wedding_id, invitation_id)`), `walk_in_request_id UUID NULL` *(FK below)*, `eligibility_source CHECK (IN ('INVITATION','WALK_IN_APPROVED'))`, `status CHECK (IN ('ELIGIBLE','REVOKED'))`, `revoked_at`, `created_at`. `UNIQUE (event_id, guest_id)`. *(Revoking invitation atomically flips `status = 'REVOKED'`!)*
- **`mmm.guest_checkin_passes`:** `id PK`, `workspace_id`, `wedding_id`, `event_id`, `eligibility_id FK → event_guest_eligibility(id)`, `token_hash BYTEA NOT NULL UNIQUE CHECK (octet_length = 32)` *(opaque random QR — **zero PII in QR payload!**)*, `status CHECK (IN ('ACTIVE','REVOKED','EXPIRED'))`, `expires_at`, `revoked_at`, `created_at`. *(Non-reusable across events!)*
- **`mmm.checkin_staff_assignments`:** `id PK`, `workspace_id`, `wedding_id`, `event_id`, `user_id FK → users(id)`, `assignment_role CHECK (IN ('EVENT_LEAD_PRIMARY','EVENT_LEAD_BACKUP','CHECKIN_STAFF'))`, `status CHECK (IN ('ACTIVE','REVOKED','EXPIRED'))`, `valid_from`, `valid_until`, `revoked_at`, `assigned_by_user_id`. *(Temporary, revocable, event-scoped — minimal guest fields only!)*
- **`mmm.checkin_events` (append-only):** `id PK`, `workspace_id`, `wedding_id`, `event_id`, `guest_id`, `pass_id UUID NULL FK → guest_checkin_passes(id)`, `entry_type CHECK (IN ('FIRST_ENTRY','RE_ENTRY'))`, `scan_method CHECK (IN ('QR_DIGITAL','QR_PRINTED','MANUAL_LOOKUP','OFFLINE_RECONCILED'))`, `outcome CHECK (IN ('VALID','ALREADY_CHECKED_IN','NOT_INVITED','REVOKED','INVALID'))`, `idempotency_key VARCHAR(150) NOT NULL`, `recorded_by_user_id FK → users(id)`, `occurred_at TIMESTAMPTZ NOT NULL`. `UNIQUE (event_id, idempotency_key)`. **Unique count rule:** `COUNT(DISTINCT guest_id) WHERE outcome = 'VALID' AND entry_type = 'FIRST_ENTRY'` *(re-entry never inflates headcount; never claim exact occupancy without exits!)*.
- **`mmm.checkin_corrections` (append-only):** `id PK`, `checkin_event_id FK → checkin_events(id)`, `corrected_outcome`, `reason TEXT NOT NULL`, `corrected_by_user_id FK → users(id)` *(Event Lead/Backup/Couple Admin ONLY — `CHECKIN_STAFF` forbidden!)*, `corrected_at`.

### 1.2 Walk-Ins & Manual Offline Fallback (4 Tables — Offline QR Deferred to R3!)
- **`mmm.walk_in_requests` *(fills missing entity!)*:** `id PK`, `workspace_id`, `wedding_id`, `event_id`, `guest_name VARCHAR(200)`, `linked_guest_id UUID NULL`, `requested_by_user_id FK → users(id)`, `status CHECK (IN ('PENDING','APPROVED','REJECTED'))`, `approved_by_user_id UUID NULL FK → users(id)`, `CHECK (approved_by_user_id IS NULL OR approved_by_user_id <> requested_by_user_id)` *(no self-approval!)*, `decision_reason TEXT NULL`, `decided_at`, `created_at`. *(Couple Admin approves; creates `event_guest_eligibility` atomically!)*
- **`mmm.offline_checkin_batches`:** `id PK`, `workspace_id`, `wedding_id`, `event_id`, `activated_at`, `reconciliation_owner_user_id FK → users(id)`, `temp_copy_disposed_at TIMESTAMPTZ NULL`, `temp_copy_disposed_by UUID NULL`, `status CHECK (IN ('ACTIVE_OUTAGE','RECONCILING','RECONCILED','DISPOSED'))`, `created_at`.
- **`mmm.offline_checkin_entries` (immutable originals):** `id PK`, `batch_id FK → offline_checkin_batches(id)`, `guest_id UUID NULL`, `recorded_name VARCHAR(200)`, `recorded_entry_type`, `offline_recorded_at TIMESTAMPTZ`, `recorded_by_user_id`, `created_at`.
- **`mmm.checkin_reconciliation_events` (append-only):** `id PK`, `batch_id`, `offline_entry_id FK → offline_checkin_entries(id)`, `matched_checkin_event_id UUID NULL`, `resolution CHECK (IN ('IMPORTED','MERGED_DUPLICATE','CONFLICT_FLAGGED','REJECTED'))`, `notes TEXT`, `reconciled_by_user_id`, `reconciled_at`.

### 1.3 Incidents & Escalation (5 Tables — `PRD §21.10`)
- **`mmm.incidents`:** `id PK`, `workspace_id`, `wedding_id`, `event_id` (`FK (wedding_id, event_id)`), `category CHECK (IN ('GUEST_ADMISSION','VENDOR_DELAY','SCHEDULE_DISRUPTION','VENUE_EQUIPMENT','LOST_PROPERTY','SECURITY_SAFETY','MEDICAL'))`, `severity CHECK (IN ('LOW','MEDIUM','HIGH','CRITICAL'))`, `status CHECK (IN ('REPORTED','ACKNOWLEDGED','ASSIGNED','IN_PROGRESS','RESOLVED','CLOSED'))`, `summary VARCHAR(250)`, `restricted_details_encrypted BYTEA NULL` *(medical/security strictly restricted!)*, `escalation_ack_due_at TIMESTAMPTZ NULL` *(configurable window, `DFR-12`)*, `reported_by_user_id UUID NULL`, `reported_by_guest_id UUID NULL` *(`GUEST` submit restricted only; cannot browse — `UDR-012 #13`!)*, `created_at`, `updated_at`, `closed_at`.
- **`mmm.incident_assignments`:** `id PK`, `incident_id FK → incidents(id)`, `assignee_user_id`, `assignment_level CHECK (IN ('PRIMARY_LEAD','BACKUP_LEAD','COUPLE_ADMIN'))`, `status CHECK (IN ('ACTIVE','HANDED_OVER','CLOSED'))`, `assigned_at`.
- **`mmm.incident_updates` (append-only):** `id PK`, `incident_id`, `previous_status`, `new_status`, `note TEXT`, `is_internal_only BOOLEAN DEFAULT TRUE`, `actor_user_id`, `created_at`.
- **`mmm.incident_escalation_events` (append-only):** `id PK`, `incident_id`, `from_level`, `to_level`, `reason`, `escalated_at`.
- **`mmm.incident_attachments`:** `id PK`, `workspace_id`, `wedding_id`, `incident_id`, `media_asset_id` (`FK (wedding_id, media_asset_id) → media_assets`), `created_at`.

---

## 2. Phase 11 — Privacy/DPDP, Retention, Support & Emergency Access (`0012_privacy_support`, 7 Tables)

- **`mmm.retention_policies`:** `id PK`, `workspace_id UUID NULL`, `data_category VARCHAR(50)` (`GUEST_CONTACTS`, `INVITE_HISTORY`, `FINANCE`, `AUDIT`, `MEDIA`, `INCIDENTS`, `PENDING_EMAIL`), `retention_days INTEGER NULL` *(NO invented defaults — `DFR-06`!)*, `action_on_expiry CHECK (IN ('RESTRICT','ANONYMISE','DELETE','REVIEW'))`, `legal_basis_note TEXT`, `approved_by TEXT NULL`, `updated_at`.
- **`mmm.legal_holds`:** `id PK`, `workspace_id`, `wedding_id UUID NULL`, `scope_type`, `target_id UUID NULL`, `reason TEXT NOT NULL`, `status CHECK (IN ('ACTIVE','RELEASED'))`, `placed_by_user_id`, `released_by_user_id UUID NULL`, `created_at`, `released_at`. *(Blocks `media_deletion_jobs` & erasure jobs while `ACTIVE`!)*
- **`mmm.data_deletion_requests` (`PRD §27.5, §28.5`):** `id PK`, `workspace_id UUID NULL`, `wedding_id UUID NULL`, `subject_user_id UUID NULL`, `subject_guest_id UUID NULL`, `request_type CHECK (IN ('ACCESS_EXPORT','CORRECTION','ERASURE','CONSENT_WITHDRAWAL','GRIEVANCE'))`, `status CHECK (IN ('RECEIVED','IDENTITY_VERIFICATION','UNDER_REVIEW','BLOCKED_RETENTION','COMPLETED','REJECTED'))`, `created_at`, `resolved_at`.
- **`mmm.privacy_request_actions` (append-only):** `id PK`, `request_id FK → data_deletion_requests(id)`, `action_type`, `details_redacted JSONB`, `actor_user_id`, `occurred_at`.
- **`mmm.support_requests` (`PRD §30.1–30.4` — `ARCH-DEC-10`):** `id PK`, `workspace_id UUID NULL`, `wedding_id UUID NULL`, `requester_user_id UUID NULL`, `category CHECK (IN ('LOGIN','ACCESS_DISPUTE','OWNERSHIP_DISPUTE','INVITE_RSVP','FINANCE_DISPUTE','NOTIFICATION','CHECKIN','SECURITY_CONCERN'))`, `status CHECK (IN ('OPEN','INVESTIGATING','ESCALATED','RESOLVED','CLOSED'))`, `summary`, `resolution_note`, `created_at`, `closed_at`.
- **`mmm.support_dispute_events` (append-only):** `id PK`, `support_request_id FK → support_requests(id)`, `event_type`, `authority_reference TEXT`, `actor_user_id`, `occurred_at`.
- **`mmm.emergency_access_grants` (`RPM §13`, `PRD §30.5`):** `id PK`, `workspace_id`, `wedding_id UUID NULL`, `grantee_user_id FK → users(id)`, `reviewer_user_id UUID NULL FK → users(id)`, `CHECK (reviewer_user_id IS NULL OR reviewer_user_id <> grantee_user_id)`, `scope_description TEXT NOT NULL`, `reason TEXT NOT NULL`, `starts_at`, `expires_at` (`> starts_at`), `revoked_at`, `reviewed_at`, `status CHECK (IN ('ACTIVE','EXPIRED','REVOKED','REVIEWED'))`. *(Cannot bypass tenant isolation, financial SoD, or immutable audit!)*

---

## 3. Phase 12 — Post-MVP / R2 / R3 / Future Boundaries *(NO Premature DDL!)*

Design individual physical specs **only** when each feature & budget is approved:
- **Mobile (`UDR-006`):** `user_refresh_tokens` (rotation families + reuse detection), `user_devices`.
- **Auth Hardening (`DFR-07`):** `mfa_methods`, `mfa_challenges`, `suspended`-account reactivation RPC.
- **Deferred Foundation Ops:** `ownership_transfer_requests` (`DFR-01`), `family_transfer_requests`, `family` deactivation (`DFR-03`), direct `end_family_membership`.
- **R2 (`PRD §§11, 12, 18, 20, 22`):** Family Decision Room, Vision Board, **Travel & Accommodation** (`accommodation_*` + flights/pickup-drop), Gallery Guest Uploads (`gallery_upload_policies`/`batches`), Embedded Livestream/Guestbook/Reactions.
- **R3 (`PRD §§21.4, 22`):** Offline QR Scanning, Moments Studio, Family Storybook.
- **Future / Experimental (`PRD §§23, 24, 32.5, 34`):** AI Coordinator (`ai_interaction_logs`, consent/redaction), Rishta Connect (**isolated schema/tenant boundary**, 18+ opt-in), `music_cue_sheets`, i18n/translations, billing/marketplace/payment gateway, advanced seating, optional PostgreSQL RLS (`DFR-05`).
