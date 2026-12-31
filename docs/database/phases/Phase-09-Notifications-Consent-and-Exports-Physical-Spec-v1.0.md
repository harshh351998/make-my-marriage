# Phase 9 Physical Database Specification v1.0 — Notifications, Consent, Announcements & Exports (`0010_comms_consent_exports`)

**Prepared:** 2026-12-29  
**Status:** **PROPOSED — NOT APPROVED FOR IMPLEMENTATION.** *(Modular MVP add-on; upgrades Phase 6b minimal `outbox_events`!)*  
**Revision:** `0010_comms_consent_exports` · **Depends on:** `0007_invitations_rsvp_outbox` (`outbox_events`, `invitation_deliveries`). *(Finance/media export templates activate only after Ph7/Ph8 exist.)*  
**Pending Decisions:** `DFR-11` (paid Email/WhatsApp Business/SMS providers & budgets), `ARCH-DEC-08` (canonical 8-state delivery enum), `ARCH-DEC-01` (announcement approval link).

---

## 1. Tables, Columns, Keys, Constraints & Indexes (15 Tables)

### 1.1 Consent Management (`PRD §§14.13, 26.7, 28.2`)
- **`mmm.communication_consents`:** `id PK`, `workspace_id`, `wedding_id`, `guest_id UUID NULL` (`FK (wedding_id, guest_id)`), `user_id UUID NULL FK → users(id)`, `CHECK (num_nonnulls(guest_id, user_id) = 1)`, `channel VARCHAR(20) CHECK (IN ('EMAIL','WHATSAPP','SMS','PHONE_CALL'))`, `purpose VARCHAR(30) CHECK (IN ('OPERATIONAL_INVITE','RSVP_UPDATES','EVENT_REMINDERS','EMERGENCY','MARKETING'))`, `status VARCHAR(20) CHECK (IN ('GRANTED','WITHDRAWN'))`, `source VARCHAR(40) NOT NULL`, `notice_version VARCHAR(40) NOT NULL`, `granted_at TIMESTAMPTZ NULL`, `withdrawn_at TIMESTAMPTZ NULL`, `updated_at`. **Partial unique:** `uq_consent_guest_chan_purp (guest_id, channel, purpose) WHERE guest_id IS NOT NULL` (and equivalent for `user_id`). *(Marketing ≠ operational; household contact consent ≠ adult marketing consent!)*
- **`mmm.communication_consent_history` (append-only):** `id PK`, `consent_id FK → communication_consents(id)`, `previous_status`, `new_status`, `source`, `notice_version`, `actor_user_id NULL`, `actor_guest_id NULL`, `occurred_at`.

### 1.2 Templates, Announcements & Quorum Approvals (`PRD §26.6`)
- **`mmm.communication_templates`:** `id PK`, `workspace_id UUID NULL`, `wedding_id UUID NULL`, `code VARCHAR(80)`, `channel`, `language VARCHAR(20) DEFAULT 'en'`, `body_template TEXT`, `version_no INTEGER`, `status CHECK (IN ('DRAFT','ACTIVE','RETIRED'))`.
- **`mmm.announcements`:** `id PK`, `workspace_id`, `wedding_id`, `severity CHECK (IN ('ROUTINE','MINOR_CHANGE','SIGNIFICANT_CHANGE','VENUE_OR_CANCEL','EMERGENCY_SAFETY'))`, `audience_scope CHECK (IN ('WEDDING_SHARED','FAMILY_SCOPED','EVENT_INVITEES','CUSTOM_RECIPIENTS'))`, `family_id UUID NULL` (`FK (wedding_id, family_id)`), `event_id UUID NULL` (`FK (wedding_id, event_id)`), `current_version_no INTEGER DEFAULT 1`, `status CHECK (IN ('DRAFT','PENDING_APPROVAL','APPROVED','SCHEDULED','PUBLISHED','CANCELLED'))`, `post_send_reviewed_at TIMESTAMPTZ NULL`, `post_send_reviewed_by UUID NULL`, `created_by_user_id FK → users(id)`, `created_at`, `updated_at`. Candidate key: `UNIQUE (wedding_id, id)`.
- **`mmm.announcement_versions`:** `id PK`, `workspace_id`, `wedding_id`, `announcement_id` (`FK (wedding_id, announcement_id)`), `version_no INTEGER`, `title VARCHAR(200)`, `body TEXT`, `material_change BOOLEAN DEFAULT FALSE`, `created_by_user_id`, `created_at`. `UNIQUE (announcement_id, version_no)`. *(Material edit invalidates approvals!)*
- **`mmm.announcement_recipients`:** `id PK`, `workspace_id`, `wedding_id`, `announcement_id`, `guest_id UUID NULL`, `user_id UUID NULL`, `CHECK (num_nonnulls(guest_id, user_id) = 1)`.
- *(Approval rows link to `mmm.approval_requests.announcement_version_id` per `ARCH-DEC-01` — sender cannot self-approve; `SIGNIFICANT_CHANGE`/`VENUE_OR_CANCEL` require 2 independent Couple Admins; `EMERGENCY_SAFETY` allows immediate send + mandatory `post_send_reviewed_at`!)*

### 1.3 Dispatches, Attempts, Webhooks & Hardened Worker
- **`mmm.message_dispatches`:** `id PK`, `workspace_id`, `wedding_id`, `announcement_id UUID NULL`, `invitation_delivery_id UUID NULL`, `consent_id UUID NULL FK → communication_consents(id)` *(worker re-checks live consent at send time!)*, `channel`, `delivery_status VARCHAR(25) CHECK (IN ('QUEUED','PROCESSING','PROVIDER_ACCEPTED','DELIVERED','FAILED_RETRYABLE','FAILED_PERMANENT','UNKNOWN','CANCELLED'))` *(`ARCH-DEC-08`)*, `idempotency_key VARCHAR(150) NOT NULL`, `provider_message_id VARCHAR(255) NULL`, `fallback_from_dispatch_id UUID NULL`, `scheduled_at`, `sent_at`, `delivered_at`, `created_at`. `UNIQUE (wedding_id, idempotency_key)`.
- **`mmm.message_delivery_attempts`:** `id PK`, `dispatch_id FK → message_dispatches(id)`, `attempt_number SMALLINT`, `provider_code VARCHAR(80) NULL`, `outcome`, `error_summary TEXT NULL` *(zero recipient PII/tokens!)*, `attempted_at`. **Max 2 transient retries w/ backoff (`HLD §13`).**
- **`mmm.provider_webhook_events`:** `id PK`, `provider VARCHAR(30)`, `provider_event_id VARCHAR(255) NOT NULL`, `signature_verified BOOLEAN NOT NULL`, `payload JSONB NOT NULL`, `processed_at TIMESTAMPTZ NULL`, `received_at`. `UNIQUE (provider, provider_event_id)`.
- **`mmm.integration_accounts`:** `id PK`, `workspace_id UUID NULL`, `provider_type CHECK (IN ('EMAIL','WHATSAPP','SMS','STORAGE','AI'))`, `provider_name VARCHAR(60)`, `config_non_secret JSONB`, `secret_ref VARCHAR(120)` *(env/secret-manager key name ONLY — zero secrets in DB!)*, `is_enabled BOOLEAN DEFAULT FALSE`, `created_at`.
- **`mmm.background_jobs` *(hardened w/ all 8 `DB v0.5 §20.2` cols!)*:** `id PK`, `workspace_id UUID NULL`, `wedding_id UUID NULL`, `job_type VARCHAR(100)`, `payload_version SMALLINT DEFAULT 1`, `payload JSONB`, `idempotency_key VARCHAR(150)`, `job_status CHECK (IN ('PENDING','LEASED','SUCCEEDED','FAILED_RETRYABLE','DEAD_LETTER','CANCELLED'))`, `attempt_count SMALLINT DEFAULT 0`, `max_attempts SMALLINT DEFAULT 3`, `available_at`, `lease_owner VARCHAR(100) NULL`, `lease_expiry TIMESTAMPTZ NULL`, `locked_at`, `completed_at`, `error_category VARCHAR(40) NULL`, `last_error_code VARCHAR(100) NULL`, `last_error_summary TEXT NULL`, `created_at`, `updated_at`. `UNIQUE (job_type, idempotency_key)`.
- **`mmm.job_attempts`:** `id PK`, `job_id FK → background_jobs(id)`, `attempt_number`, `worker_id`, `started_at`, `finished_at`, `outcome`, `error_code`.
- **`mmm.job_dead_letters`:** `id PK`, `job_id UNIQUE FK → background_jobs(id)`, `reason_code`, `replayed_by_user_id UUID NULL`, `replayed_at TIMESTAMPTZ NULL`, `quarantined_at`.

### 1.4 Privacy-Safe Exports (`PRD §27.4`, `RPM §11`)
- **`mmm.data_export_requests`:** `id PK`, `workspace_id`, `wedding_id`, `export_category VARCHAR(40)` (`GUESTS_SHARED`, `GUESTS_FAMILY`, `ATTENDANCE`, `FINANCE`, `VENDORS`, `FULL_BACKUP`), `requested_by_user_id FK → users(id)`, `approved_by_user_id UUID NULL`, `reason TEXT`, `included_fields JSONB`, `row_count INTEGER NULL`, `media_asset_id UUID NULL` (`FK (wedding_id, media_asset_id)` — stored in private `exports/` prefix, zero PII in filename!), `status CHECK (IN ('REQUESTED','APPROVED','PROCESSING','READY','EXPIRED','FAILED','DENIED'))`, `expires_at TIMESTAMPTZ NULL`, `created_at`, `completed_at`. *(Keep `report.finance.export`; `finance.report.export` permanently removed per `UDR-012 #12`!)*
- **`mmm.export_download_logs` (append-only):** `id PK`, `export_request_id FK → data_export_requests(id)`, `downloaded_by_user_id FK → users(id)`, `downloaded_at`, `ip_hmac BYTEA(32) NULL`.

---

## 2. Prior-Table Alterations & Test Matrix
- Add `FK (consent_id) → mmm.communication_consents(id)` on `mmm.invitation_deliveries` (`0007`).
- Add `announcement_version_id UUID NULL` + FK to `mmm.approval_requests` (`0008`).
- **Tests:** Worker denies sending when consent withdrawn *after* queuing; `PROVIDER_ACCEPTED` never reports `DELIVERED`; duplicate webhook ignored; sender cannot self-approve `SIGNIFICANT_CHANGE` announcement; cross-channel fallback blocked without consent on target channel; `FAM_VIEWER` sees only published shared announcements (`UDR-012 #3`); `GUEST` sees only intended-for-them (`UDR-012 #4`); concurrent `SKIP LOCKED` workers claim zero duplicate jobs; export excludes private family finance/contacts and logs download.
