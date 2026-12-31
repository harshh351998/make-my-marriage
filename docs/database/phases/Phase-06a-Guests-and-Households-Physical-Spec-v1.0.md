# Phase 6a Physical Database Specification v1.0 — Guests & Households (`0006_guests_households`)

**Prepared:** 2026-12-29  
**Status:** **PROPOSED — NOT APPROVED FOR IMPLEMENTATION.** *(Safe to build in parallel with Phase 5 — depends only on `0002`–`0004`!)*  
**Revision:** `0006_guests_households` · **Depends on:** `0004_lifecycle_idempotency_planner`.  
**Open Decisions Before DDL:** `DFR-08` (contact encryption / KMS key management, HMAC dedupe secret, CSV multi-step API rules).

---

## 1. Tables, Columns, Keys, Constraints & Indexes (11 Tables)

### 1.1 `mmm.households`
- `id PK`, `workspace_id`, `wedding_id` (`FK (workspace_id, wedding_id) → weddings(workspace_id, id)`), `household_name VARCHAR(200) NOT NULL CHECK (btrim(household_name) <> '')`, `affiliation VARCHAR(20) CHECK (IN ('BRIDE','GROOM','MUTUAL','UNASSIGNED'))`, `owner_family_id UUID NULL` (`FK (wedding_id, owner_family_id) → families(wedding_id, id)`), `primary_contact_guest_id UUID NULL` *(deferred comp FK added after `guests` exists!)*, `address_encrypted BYTEA NULL` *(app-encrypted)*, `city VARCHAR(100) NULL`, `visibility VARCHAR(25) CHECK (IN ('BRIDE_PRIVATE','GROOM_PRIVATE','SHARED','CREATOR_PRIVATE'))`, `assigned_organiser_user_id UUID NULL FK → users(id)`, `status VARCHAR(20) DEFAULT 'ACTIVE' CHECK (IN ('ACTIVE','ARCHIVED'))`, `version INTEGER NOT NULL DEFAULT 1`, `created_by_user_id FK → users(id)`, `created_at`, `updated_at`.
- **Candidate keys:** `UNIQUE (wedding_id, id)`, `UNIQUE (workspace_id, wedding_id, id)`.
- **Deferred composite FK:** `fk_households_primary_guest`: `(wedding_id, id, primary_contact_guest_id) → mmm.guests(wedding_id, household_id, id) DEFERRABLE INITIALLY DEFERRED ON DELETE RESTRICT`.
- **Index:** `ix_households_wedding_aff_status (wedding_id, affiliation, status)`.

### 1.2 `mmm.guests` *(phone/email strictly optional — `PRD §13.1`!)*
- `id PK`, `workspace_id`, `wedding_id` (`FK → weddings(ws,id)`), `household_id UUID NOT NULL` (`FK (wedding_id, household_id) → households(wedding_id, id)` — current household mirror), `linked_user_id UUID NULL FK → users(id)`, `full_name VARCHAR(200) NOT NULL CHECK (btrim(full_name) <> '')`, `guest_affiliation VARCHAR(20) CHECK (IN ('BRIDE','GROOM','MUTUAL','UNASSIGNED'))`, `age_group VARCHAR(20) CHECK (IN ('ADULT','CHILD','INFANT','UNKNOWN'))`, `guest_category VARCHAR(25) CHECK (IN ('PRIMARY','FAMILY_MEMBER','PLUS_ONE_NAMED','PLUS_ONE_UNNAMED'))`, `relationship VARCHAR(100) NULL`, `record_owner_family_id UUID NULL` (`FK (wedding_id, record_owner_family_id) → families(wedding_id, id)`), `visibility VARCHAR(25) CHECK (IN ('BRIDE_PRIVATE','GROOM_PRIVATE','SHARED','CREATOR_PRIVATE'))`, `assigned_organiser_user_id UUID NULL FK → users(id)`, `private_notes_encrypted BYTEA NULL`, `status VARCHAR(20) DEFAULT 'ACTIVE' CHECK (IN ('ACTIVE','ARCHIVED','MERGED'))`, `merged_into_guest_id UUID NULL` (`FK (wedding_id, merged_into_guest_id) → guests(wedding_id, id)`), `version INTEGER NOT NULL DEFAULT 1`, `created_at`, `updated_at`.
- **Candidate keys:** `UNIQUE (wedding_id, id)`, `UNIQUE (wedding_id, household_id, id)` *(target for `households.primary_contact_guest_id` & `household_rsvp_submission_items`!)*.
- **Constraint:** `CHECK (merged_into_guest_id IS NULL OR merged_into_guest_id <> id)`.
- **Index:** `ix_guests_wedding_hh_status (wedding_id, household_id, status)`.

### 1.3 `mmm.household_memberships` *(preserves household transfer history — `PRD §13.5`)*
- `id PK`, `workspace_id`, `wedding_id`, `household_id` (`FK (wedding_id, household_id)`), `guest_id` (`FK (wedding_id, guest_id)`), `status VARCHAR(20) CHECK (IN ('ACTIVE','TRANSFERRED_OUT','REMOVED'))`, `joined_at`, `ended_at`, `reason TEXT NULL`, `created_by_user_id FK → users(id)`.
- **Partial unique:** `uq_hhm_active_guest (guest_id) WHERE status = 'ACTIVE'`. *(Transfer atomically ends old row, inserts new row, updates `guests.household_id`, preserves all invitation & RSVP history!)*

### 1.4 `mmm.guest_contacts` *(encrypted + HMAC dedupe hash — `DFR-08`)*
- `id PK`, `workspace_id`, `wedding_id`, `guest_id` (`FK (wedding_id, guest_id)`), `contact_type VARCHAR(20) CHECK (IN ('PHONE','EMAIL','WHATSAPP'))`, `contact_value_encrypted BYTEA NOT NULL` *(resolved from `PDD v0.3` `BYTEA or TEXT` ambiguity: AEAD ciphertext `BYTEA` with key version prefix!)*, `key_version SMALLINT NOT NULL DEFAULT 1`, `contact_normalized_hmac BYTEA NOT NULL CHECK (octet_length(contact_normalized_hmac) = 32)` *(keyed HMAC-SHA256 for per-wedding dedupe — never exposed!)*, `is_primary BOOLEAN NOT NULL DEFAULT FALSE`, `verified_at TIMESTAMPTZ NULL`, `status VARCHAR(20) DEFAULT 'ACTIVE' CHECK (IN ('ACTIVE','INVALID','REMOVED'))`, `created_at`.
- **Index:** `ix_guest_contacts_dedupe (wedding_id, contact_type, contact_normalized_hmac) WHERE status = 'ACTIVE'`.

### 1.5 `mmm.guest_preferences` *(dietary / allergy / accessibility — field-restricted!)*
- `id PK`, `workspace_id`, `wedding_id`, `guest_id` (`FK (wedding_id, guest_id)`), `event_id UUID NULL` *(optional event-specific meal FK added in `0007` or now if `0005` runs first)*, `preference_type VARCHAR(30) CHECK (IN ('DIETARY','ALLERGY','ACCESSIBILITY','MEAL_SPECIAL','SEATING_NOTE'))`, `preference_value JSONB NOT NULL`, `sensitivity_class VARCHAR(25) DEFAULT 'SENSITIVE_SAFETY' CHECK (IN ('STANDARD','SENSITIVE_SAFETY','ACCESSIBILITY'))`, `recorded_by_user_id FK → users(id)`, `updated_at`.

### 1.6 `mmm.guest_relationships` *(fixes missing comp FKs & self-check in `PDD v0.3`!)*
- `id PK`, `workspace_id`, `wedding_id`, `guest_id`, `related_guest_id` (both comp FK → `guests(wedding_id, id)`), `relationship_type VARCHAR(30) CHECK (IN ('GUARDIAN_OF','DEPENDANT_OF','SPOUSE_OF','PARENT_OF','CHILD_OF','PLUS_ONE_OF'))`, `status VARCHAR(20) CHECK (IN ('ACTIVE','ENDED'))`, `verified_by_user_id UUID NULL FK → users(id)`, `created_at`.
- **Constraints:** `CHECK (guest_id <> related_guest_id)`; partial unique `(guest_id, related_guest_id, relationship_type) WHERE status = 'ACTIVE'`.

### 1.7 `mmm.household_contact_delegations` *(consolidates 3 `DB v0.5` delegation tables + adds `wedding_id`!)*
- `id PK`, `workspace_id`, `wedding_id`, `household_id` (`FK (wedding_id, household_id)`), `delegate_guest_id` (`FK (wedding_id, guest_id)`), `subject_guest_id` (`FK (wedding_id, guest_id)`), `delegation_type VARCHAR(30) CHECK (IN ('RSVP_FOR_ADULT','MANAGE_DEPENDANT','HOUSEHOLD_CONTACT'))`, `status VARCHAR(20) CHECK (IN ('PENDING','ACTIVE','REVOKED','EXPIRED'))`, `starts_at`, `expires_at`, `revoked_at`, `approved_by_user_id UUID NULL FK → users(id)`, `created_at`.
- **Check:** `delegate_guest_id <> subject_guest_id` *(adult self-response uses direct access, not delegation)*.

### 1.8 `mmm.guest_change_requests`
- Covers adult self-corrections & household contact requests to add/remove/transfer guests (`PRD §13.5`): `id PK`, `workspace_id`, `wedding_id`, `household_id`, `guest_id NULL`, `request_type CHECK (IN ('ADD_GUEST','REMOVE_GUEST','TRANSFER_HOUSEHOLD','CORRECT_DETAILS'))`, `proposed_payload JSONB NOT NULL`, `requested_by_guest_id NULL`, `requested_by_user_id NULL`, `status CHECK (IN ('PENDING','APPROVED','REJECTED','CANCELLED'))`, `reviewed_by_user_id NULL`, `reviewed_at`, `created_at`.

### 1.9 `mmm.guest_import_batches`, `1.10 guest_import_rows`, `1.11 guest_duplicate_review_items`
- `guest_import_batches`: `id PK`, `workspace_id`, `wedding_id`, `family_id NULL`, `media_asset_id UUID NULL` *(links uploaded CSV/XLSX in `media_assets`!)*, `status CHECK (IN ('UPLOADED','PREVIEW_READY','DUPLICATE_REVIEW','CONFIRMED','CANCELLED','FAILED'))`, `idempotency_key VARCHAR(150) NOT NULL`, `total_rows`, `valid_rows`, `error_rows`, `duplicate_rows`, `created_by_user_id`, `confirmed_at`, `created_at`. `UNIQUE (wedding_id, idempotency_key)`. **Never auto-sends invitations (`PRD §13.7`)!**
- `guest_import_rows`: `id PK`, `batch_id FK → guest_import_batches(id)`, `row_number INTEGER`, `raw_payload_encrypted BYTEA`, `validation_status CHECK (IN ('VALID','ERROR','DUPLICATE_SUSPECT','IMPORTED','SKIPPED'))`, `errors JSONB NULL`, `created_guest_id UUID NULL`. `UNIQUE (batch_id, row_number)`.
- `guest_duplicate_review_items`: `id PK`, `workspace_id`, `wedding_id`, `batch_id NULL`, `guest_a_id`, `guest_b_id` *(both comp FK → `guests(wedding_id,id)`, `CHECK (guest_a_id < guest_b_id)`)*, `match_reason VARCHAR(60)`, `status CHECK (IN ('OPEN','MERGED','NOT_DUPLICATE'))`, `reviewed_by_user_id NULL`, `reviewed_at`, `created_at`.

---

## 2. Privacy, Field Projection & Test Matrix
- **Field filtering BEFORE pagination (`API v1.0 §9.4`):** `COUPLE_ADMIN` gets **summary counts only** for `BRIDE_PRIVATE`/`GROOM_PRIVATE` guests; `FAM_VIEWER` = **deny private guests (`UDR-012 #1`)**; small-group suppression suppresses buckets `< threshold` (configurable).
- **Tests:** Guest w/ zero phone/email succeeds; circular `primary_contact_guest_id` deferred FK catches wrong-household guest; transfer keeps `household_memberships` history; cross-wedding relationship/delegation rejected; CSV import never emits `outbox_events`; HMAC dedupe matches without decrypting; `COUPLE_ADMIN` denied private guest contacts/addresses/notes; allergy hidden from non-catering/non-safety roles.
