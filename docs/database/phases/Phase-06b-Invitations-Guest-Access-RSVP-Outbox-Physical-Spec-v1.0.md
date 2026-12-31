# Phase 6b Physical Database Specification v1.0 — Invitations, Guest Access, RSVP & Min Outbox (`0007_invitations_rsvp_outbox`)

**Prepared:** 2026-12-29  
**Status:** **PROPOSED — NOT APPROVED FOR IMPLEMENTATION.**  
**Revision:** `0007_invitations_rsvp_outbox` · **Depends on:** `0005_events_venues_tasks_media` AND `0006_guests_households`.  
**Open Decisions Blocking Execution:** `DFR-08` (link TTL 30d, OTP 5m/5 tries/60s/3/hr), `ARCH-DEC-08` (canonical delivery states), `ARCH-DEC-09` (Couple Admin offline RSVP rule), **`UDR-003` hard-blocks `M5b` real personal data**.

---

## 1. Tables, Columns, Keys, Constraints & Indexes (14 Tables)

### 1.1 `mmm.event_invitations` *(strictly separated from RSVP status!)*
- `id PK`, `workspace_id`, `wedding_id`, `event_id` (`FK (wedding_id, event_id) → events(wedding_id, id)`), `guest_id` (`FK (wedding_id, guest_id) → guests(wedding_id, id)`), `household_id` (`FK (wedding_id, household_id) → households(wedding_id, id)`), `invitation_status VARCHAR(20) CHECK (IN ('DRAFT','READY','SENT','CANCELLED'))`, `current_version_no INTEGER NOT NULL DEFAULT 1`, `rsvp_deadline_at TIMESTAMPTZ NULL`, `invited_at TIMESTAMPTZ NULL`, `cancelled_at TIMESTAMPTZ NULL`, `created_by_user_id FK → users(id)`, `version INTEGER NOT NULL DEFAULT 1`, `created_at`, `updated_at`.
- **Unique:** `uq_event_inv_event_guest (event_id, guest_id)` + candidate keys `UNIQUE (wedding_id, id)`, `UNIQUE (wedding_id, household_id, guest_id, id)`.

### 1.2 `mmm.invitation_versions` *(tracks revisions & physical re-print requirement — `PRD §14.11`)*
- `id PK`, `workspace_id`, `wedding_id`, `invitation_id` (`FK (wedding_id, invitation_id)`), `version_no INTEGER NOT NULL`, `message_snapshot JSONB NOT NULL`, `diff_summary JSONB NULL`, `requires_physical_replacement BOOLEAN NOT NULL DEFAULT FALSE`, `replacement_confirmed_at TIMESTAMPTZ NULL`, `created_by_user_id`, `created_at`. `UNIQUE (invitation_id, version_no)`.

### 1.3 `mmm.invitation_deliveries` *(supports digital, physical handover & phone call — `PRD §§14.3–14.4`!)*
- `id PK`, `workspace_id`, `wedding_id`, `invitation_id` (`FK (wedding_id, invitation_id)`), `invitation_version_no INTEGER NOT NULL`, `channel VARCHAR(25) CHECK (IN ('WHATSAPP','SMS','EMAIL','PHONE_CALL','PHYSICAL_CARD','FAMILY_REP'))`, `attempt_number SMALLINT NOT NULL DEFAULT 1`, `delivery_status VARCHAR(25) CHECK (IN ('QUEUED','PROCESSING','PROVIDER_ACCEPTED','DELIVERED','FAILED_RETRYABLE','FAILED_PERMANENT','UNKNOWN','CANCELLED'))` *(`ARCH-DEC-08`)*, `physical_status VARCHAR(25) NULL CHECK (physical_status IS NULL OR physical_status IN ('NOT_PREPARED','PREPARED','HANDED_OVER','DELIVERY_PENDING','CONFIRMED_RECEIVED','RETURNED','CANCELLED'))`, `phone_call_status VARCHAR(25) NULL CHECK (phone_call_status IS NULL OR phone_call_status IN ('NOT_CALLED','ATTEMPTED','CONNECTED','COMMUNICATED','FOLLOW_UP_REQUIRED','UNREACHABLE'))`, `recipient_contact_encrypted BYTEA NULL`, `handover_to_name VARCHAR(150) NULL`, `call_notes TEXT NULL`, `consent_id UUID NULL` *(FK added in Ph9 `0010`!)*, `provider_message_id VARCHAR(255) NULL`, `idempotency_key VARCHAR(150) NOT NULL`, `sent_at`, `delivered_at`, `failed_at`, `failure_reason TEXT NULL`, `recorded_by_user_id UUID NULL FK → users(id)`, `created_at`.
- **Unique:** `uq_inv_deliv_idemp (wedding_id, idempotency_key)`. **Rule:** Handover ≠ verified receipt; phone call requires **zero** audio recording; provider accepted ≠ delivered.

### 1.4 `mmm.invitation_delivery_events` & 1.5 `mmm.invitation_revocations`
- `invitation_delivery_events`: `id PK`, `delivery_id FK → invitation_deliveries(id)`, `provider_event_id VARCHAR(255) NULL`, `event_type VARCHAR(40)`, `event_payload JSONB NOT NULL`, `occurred_at`, `received_at`. Partial unique `(provider_event_id) WHERE provider_event_id IS NOT NULL` (webhook dedupe).
- `invitation_revocations`: append-only (`id PK`, `workspace_id`, `wedding_id`, `invitation_id`, `revoked_by_user_id`, `reason TEXT`, `revoked_at`). Triggers revocation of linked `guest_access_links` & future `event_guest_eligibility` (`Ph10`).

### 1.6 `mmm.guest_access_links` *(no PII in URLs; SHA-256 `BYTEA(32)` — `UDR-002`)*
- `id PK`, `workspace_id`, `wedding_id` (`FK → weddings(ws,id)`), `household_id UUID NULL` (`FK (wedding_id, household_id)`), `guest_id UUID NULL` (`FK (wedding_id, guest_id)`), `CHECK (num_nonnulls(household_id, guest_id) = 1)`, `token_hash BYTEA NOT NULL UNIQUE CHECK (octet_length(token_hash) = 32)`, `access_purpose VARCHAR(30) CHECK (IN ('VIEW_INVITATION','SUBMIT_RSVP','VIEW_GUEST_PORTAL','VIEW_EVENT_DETAILS'))`, `status VARCHAR(20) CHECK (IN ('ACTIVE','REVOKED','EXPIRED'))`, `expires_at TIMESTAMPTZ NOT NULL`, `revoked_at TIMESTAMPTZ NULL`, `created_by_user_id UUID NULL`, `created_at`.

### 1.7 `mmm.guest_otp_challenges` & 1.8 `mmm.guest_sessions` & 1.9 `mmm.guest_access_events`
- `guest_otp_challenges`: `id PK`, `guest_access_link_id FK → guest_access_links(id)`, `target_contact_id UUID NULL FK → guest_contacts(id)`, `challenge_hash BYTEA NOT NULL UNIQUE CHECK (octet_length = 32)`, `delivery_channel VARCHAR(20) CHECK (IN ('SMS','EMAIL','WHATSAPP'))`, `attempt_count SMALLINT NOT NULL DEFAULT 0`, `max_attempts SMALLINT NOT NULL DEFAULT 5`, `expires_at TIMESTAMPTZ NOT NULL`, `consumed_at TIMESTAMPTZ NULL`, `invalidated_at TIMESTAMPTZ NULL`, `created_at`. `CHECK (NOT (consumed_at IS NOT NULL AND invalidated_at IS NOT NULL))`.
- `guest_sessions`: `id PK`, `guest_access_link_id FK → guest_access_links(id)`, `session_token_hash BYTEA NOT NULL UNIQUE CHECK (octet_length = 32)`, `verified_at`, `created_at`, `last_seen_at`, `idle_expires_at`, `absolute_expires_at`, `revoked_at`. **Completely separate from `mmm.user_sessions` — never upgrades to platform user account!**
- `guest_access_events`: append-only (`id PK`, `wedding_id`, `guest_access_link_id`, `event_type`, `outcome`, `ip_hmac BYTEA(32) NULL`, `created_at`). Zero raw tokens/OTPs!

### 1.10 `mmm.rsvp_responses` *(1 current row per invitation — fixes `PDD v0.3` gap!)*
- `id PK`, `workspace_id`, `wedding_id`, `invitation_id UUID NOT NULL` (`FK (wedding_id, invitation_id) → event_invitations(wedding_id, id)`), `response_status VARCHAR(20) CHECK (IN ('NOT_INVITED','PENDING','ACCEPTED','DECLINED','MAYBE','WAITLISTED','CANCELLED'))`, `plus_one_count SMALLINT NOT NULL DEFAULT 0 CHECK (plus_one_count >= 0)`, `responded_by_guest_id UUID NULL` (`FK (wedding_id, responded_by_guest_id)`), `responded_by_user_id UUID NULL FK → users(id)`, `authority_type VARCHAR(30) CHECK (IN ('SELF_VERIFIED','HOUSEHOLD_DELEGATION','GUARDIAN','ORGANISER_OFFLINE','ADMIN_CORRECTION'))`, `response_source VARCHAR(30) CHECK (IN ('GUEST_PORTAL','WHATSAPP','SMS','PHONE_CALL','PHYSICAL','FAMILY_REP','ORGANISER_ENTERED'))`, `delegation_id UUID NULL FK → household_contact_delegations(id)`, `is_digitally_verified BOOLEAN NOT NULL DEFAULT FALSE`, `disputed_flag BOOLEAN NOT NULL DEFAULT FALSE`, `response_version INTEGER NOT NULL DEFAULT 1`, `responded_at TIMESTAMPTZ NOT NULL`, `updated_at TIMESTAMPTZ NOT NULL`.
- **Unique:** `uq_rsvp_invitation (invitation_id)` *(1 authoritative current row)*.
- **Integrity CHECK:** `CHECK (NOT (is_digitally_verified = TRUE AND response_source IN ('PHONE_CALL','PHYSICAL','ORGANISER_ENTERED')))` *(offline entry can **never** masquerade as digitally verified — `PRD §14.7`!)*.

### 1.11 `mmm.rsvp_response_history`
- Append-only (`id PK`, `rsvp_response_id FK → rsvp_responses(id)`, `previous_status`, `new_status`, `previous_authority`, `new_authority`, `response_source`, `changed_by_guest_id NULL`, `changed_by_user_id NULL`, `change_reason TEXT NULL`, `response_version INTEGER`, `created_at`).

### 1.12 `mmm.household_rsvp_submissions` & 1.13 `mmm.household_rsvp_submission_items` *(fixes missing tenant cols!)*
- `household_rsvp_submissions`: `id PK`, `workspace_id`, `wedding_id`, `household_id` (`FK (wedding_id, household_id)`), `submitted_by_guest_id` (`FK (wedding_id, submitted_by_guest_id)`), `submitted_by_user_id UUID NULL FK → users(id)`, `submission_status CHECK (IN ('SUBMITTED','PARTIALLY_APPLIED','CONFLICT_FLAGGED'))`, `submitted_at`, `created_at`. Candidate key: `UNIQUE (wedding_id, household_id, id)`.
- `household_rsvp_submission_items`: `id PK`, `workspace_id`, `wedding_id`, `household_id`, `submission_id` (`FK (wedding_id, household_id, submission_id)`), `guest_id`, `invitation_id` (`FK (wedding_id, household_id, guest_id, invitation_id) → event_invitations` — proves same wedding & same household!), `requested_status VARCHAR(20)`, `applied_outcome CHECK (IN ('APPLIED','OVERRIDDEN_BY_ADULT','DELEGATION_REQUIRED','REJECTED'))`, `created_at`. `UNIQUE (submission_id, guest_id)`.

### 1.14 `mmm.outbox_events` *(minimal Phase 6b durable invitation queue — expanded by Ph9 worker)*
- `id PK`, `workspace_id UUID NULL`, `wedding_id UUID NULL`, `aggregate_type VARCHAR(60) NOT NULL`, `aggregate_id UUID NOT NULL`, `event_type VARCHAR(100) NOT NULL`, `idempotency_key VARCHAR(150) NOT NULL`, `payload JSONB NOT NULL` *(never raw tokens/OTPs/secrets!)*, `status VARCHAR(20) CHECK (IN ('PENDING','LEASED','PROCESSED','FAILED'))`, `attempt_count SMALLINT NOT NULL DEFAULT 0`, `available_at TIMESTAMPTZ NOT NULL`, `lease_owner VARCHAR(100) NULL`, `lease_expires_at TIMESTAMPTZ NULL`, `processed_at TIMESTAMPTZ NULL`, `created_at`.
- **Unique:** `uq_outbox_idemp (event_type, idempotency_key)`. **Index:** `ix_outbox_poll (status, available_at) WHERE status IN ('PENDING','LEASED')`.

---

## 2. Test Matrix (Phase 6b / `M5a` & `M5b`)
1. Verified adult `SELF_VERIFIED` RSVP overrides prior `HOUSEHOLD_DELEGATION`/`FAMILY_REP` response and flags dispute if reversed (`PRD §14.10`).
2. `ORGANISER_ENTERED` RSVP with `is_digitally_verified = TRUE` rejected by DB `CHECK`.
3. Cross-household item in `household_rsvp_submission_items` rejected by composite FK.
4. Concurrent OTP verify race → exact 1 winner; resend invalidates prior OTP; revoked guest link kills `guest_sessions` immediately.
5. `outbox_events` claim via `FOR UPDATE SKIP LOCKED` guarantees no double-send across 2 worker loops.
6. `COUPLE_ADMIN` offline RSVP on private family guest without family grant denied (`ARCH-DEC-09`).
7. **`M5b` gate:** Zero real personal data allowed until `UDR-003` resolved + HTTPS/TLS + tested backup restore + log redaction + encryption keys active.
