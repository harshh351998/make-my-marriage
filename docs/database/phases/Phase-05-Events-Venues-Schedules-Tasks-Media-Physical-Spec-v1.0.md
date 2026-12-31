# Phase 5 Physical Database Specification v1.0 — Events, Venues, Schedules, Tasks & Basic Media (`0005_events_venues_tasks_media`)

**Prepared:** 2026-12-29  
**Status:** **PROPOSED — NOT APPROVED FOR IMPLEMENTATION.**  
**Revision:** `0005_events_venues_tasks_media` · **Depends on:** `0004_lifecycle_idempotency_planner`.  
**Pending Decisions:** `ARCH-DEC-04` (minimal `media_assets` in Ph5), `ARCH-DEC-05` (reusable wedding-scoped `venues`), optional `dress_code` field.

---

## 1. Tables, Columns, Keys, Constraints & Indexes (15 Tables)

### 1.1 `mmm.venues` *(fixes dangling `events.venue_id` — `ARCH-DEC-05`)*
| Column | Type | Null | Constraint / Notes |
|---|---|---|---|
| `id` | `UUID` | NO | `PK` |
| `workspace_id`, `wedding_id` | `UUID` | NO | `FK (workspace_id, wedding_id) → mmm.weddings(workspace_id, id)` |
| `name` | `VARCHAR(200)` | NO | `CHECK (btrim(name) <> '')` |
| `address_line1`, `address_line2`, `city`, `state`, `postal_code`, `country_code` | `VARCHAR` / `CHAR(2)` | YES | `country_code DEFAULT 'IN'` |
| `map_url` | `TEXT` | YES | Validated `https://` only |
| `capacity` | `INTEGER` | YES | `CHECK (capacity IS NULL OR capacity > 0)` |
| `contact_name`, `contact_phone` | `VARCHAR` | YES | Restricted from public website by default |
| `visibility` | `VARCHAR(20)` | NO | `DEFAULT 'PRIVATE_GUEST_PORTAL' CHECK (IN ('INTERNAL','PRIVATE_GUEST_PORTAL','PUBLIC_OK'))` |
| `version` | `INTEGER` | NO | `DEFAULT 1` |
| `deleted_at` | `TIMESTAMPTZ` | YES | Soft delete |
| `created_at`, `updated_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` |
- **Candidate key:** `UNIQUE (wedding_id, id)`.

### 1.2 `mmm.events` *(includes all missing `DB v0.5 §9.2` cols!)*
- `id PK`, `workspace_id`, `wedding_id` (`FK → weddings(ws,id)`), `venue_id UUID NULL` (`FK (wedding_id, venue_id) → venues(wedding_id, id)`), `name VARCHAR(200) NOT NULL`, `event_type VARCHAR(60) NOT NULL` (`ENGAGEMENT`, `MEHENDI`, `HALDI`, `SANGEET`, `CEREMONY`, `RECEPTION`, `CUSTOM`), `description TEXT NULL`, `dress_code VARCHAR(120) NULL`, `starts_at TIMESTAMPTZ NOT NULL`, `ends_at TIMESTAMPTZ NOT NULL CHECK (ends_at > starts_at)`, `timezone VARCHAR(64) NOT NULL` (IANA), `all_day BOOLEAN NOT NULL DEFAULT FALSE`, `local_start_date DATE NULL`, `local_end_date DATE NULL`, `doors_open_at TIMESTAMPTZ NULL`, `setup_start_at TIMESTAMPTZ NULL`, `setup_end_at TIMESTAMPTZ NULL`, `rsvp_deadline_at TIMESTAMPTZ NULL`, `capacity INTEGER NULL CHECK (capacity IS NULL OR capacity > 0)`, `visibility VARCHAR(25) DEFAULT 'PRIVATE_INVITE_ONLY' CHECK (IN ('INTERNAL','PRIVATE_INVITE_ONLY','PUBLIC_SUMMARY_OK'))`, `status VARCHAR(20) DEFAULT 'DRAFT' CHECK (IN ('DRAFT','SCHEDULED','LIVE','COMPLETED','CANCELLED'))`, `cancelled_at TIMESTAMPTZ NULL`, `version INTEGER NOT NULL DEFAULT 1`, `created_by_user_id FK → users(id)`, `created_at`, `updated_at`.
- **Candidate keys:** `UNIQUE (wedding_id, id)`, `UNIQUE (workspace_id, wedding_id, id)`.
- **Index:** `ix_events_wedding_start (wedding_id, starts_at)`.

### 1.3 `mmm.event_versions` & 1.4 `mmm.event_change_history`
- `event_versions`: `id PK`, `workspace_id`, `wedding_id`, `event_id` (`FK (wedding_id, event_id) → events(wedding_id, id)`), `version_no INTEGER NOT NULL`, `snapshot JSONB NOT NULL`, `changed_by_user_id FK → users(id)`, `change_reason TEXT NULL`, `created_at`. `UNIQUE (event_id, version_no)`.
- `event_change_history`: append-only (`id PK`, `workspace_id`, `wedding_id`, `event_id`, `change_type`, `before_snapshot`, `after_snapshot`, `requires_guest_notice BOOLEAN`, `actor_user_id`, `reason`, `occurred_at`).

### 1.5 `mmm.event_schedule_items` & 1.6 `mmm.event_schedule_versions` *(strict internal vs guest separation!)*
- `event_schedule_items`: `id PK`, `workspace_id`, `wedding_id`, `event_id` (`FK (wedding_id, event_id) → events(wedding_id, id)`), `audience VARCHAR(20) NOT NULL CHECK (IN ('INTERNAL_OPS','GUEST_FACING'))`, `title VARCHAR(200) NOT NULL`, `details TEXT NULL`, `starts_at TIMESTAMPTZ NOT NULL`, `ends_at TIMESTAMPTZ NULL CHECK (ends_at IS NULL OR ends_at >= starts_at)`, `sort_order INTEGER NOT NULL DEFAULT 0`, `linked_internal_item_id UUID NULL` (`FK → event_schedule_items(id)` — dependency flag per `HLD §15` without auto-mutating guest schedule!), `needs_guest_review BOOLEAN NOT NULL DEFAULT FALSE`, `status VARCHAR(20) DEFAULT 'ACTIVE' CHECK (IN ('ACTIVE','CANCELLED'))`, `version INTEGER NOT NULL DEFAULT 1`, `created_at`, `updated_at`.
- **Index:** `ix_sched_event_audience (event_id, audience, starts_at)`.
- `event_schedule_versions`: `id PK`, `workspace_id`, `wedding_id`, `event_id`, `audience CHECK (IN ('INTERNAL_OPS','GUEST_FACING'))`, `version_no INTEGER NOT NULL`, `published_snapshot JSONB NOT NULL`, `approved_by_user_id UUID NULL FK → users(id)`, `published_at TIMESTAMPTZ NOT NULL`. `UNIQUE (event_id, audience, version_no)`.

### 1.7 `mmm.media_assets` *(minimal MVP attachment core — `ARCH-DEC-04`)*
| Column | Type | Null | Constraint / Notes |
|---|---|---|---|
| `id` | `UUID` | NO | `PK` |
| `workspace_id`, `wedding_id` | `UUID` | NO | `FK (workspace_id, wedding_id) → mmm.weddings(workspace_id, id)` |
| `storage_backend` | `VARCHAR(10)` | NO | `CHECK (IN ('LOCAL','S3'))` |
| `storage_bucket` | `VARCHAR(120)` | YES | NULL for `LOCAL` |
| `object_key` | `VARCHAR(500)` | NO | Canonical key (zero PII/original filename!); `UNIQUE (storage_backend, storage_bucket, object_key)` |
| `original_filename_sanitized` | `VARCHAR(255)` | NO | Stripped of path chars & control chars |
| `mime_type` | `VARCHAR(120)` | NO | Verified magic-byte MIME (no SVG/HTML/EXE) |
| `size_bytes` | `BIGINT` | NO | `CHECK (size_bytes > 0)` |
| `checksum_sha256` | `BYTEA` | YES | `CHECK (checksum_sha256 IS NULL OR octet_length(checksum_sha256) = 32)` |
| `scan_status` | `VARCHAR(20)` | NO | `DEFAULT 'PENDING' CHECK (IN ('PENDING','CLEAN','QUARANTINED','FAILED'))` |
| `status` | `VARCHAR(25)` | NO | `CHECK (IN ('RESERVED','VERIFICATION_PENDING','PROCESSING','AVAILABLE','QUARANTINED','FAILED_VALIDATION','PENDING_DELETE','DELETED'))` |
| `visibility` | `VARCHAR(25)` | NO | `DEFAULT 'PRIVATE' CHECK (IN ('PRIVATE','FAMILY_SCOPED','WEDDING_SHARED','PUBLIC_PUBLISHED'))` |
| `uploaded_by_user_id` | `UUID` | NO | `FK → mmm.users(id)` |
| `deleted_at` | `TIMESTAMPTZ` | YES | Soft stop on downloads |
| `created_at`, `updated_at` | `TIMESTAMPTZ` | NO | `clock_timestamp()` |
- **Candidate key:** `UNIQUE (wedding_id, id)`.

### 1.8 `mmm.tasks`, `1.9 task_assignments`, `1.10 task_dependencies`, `1.11 task_comments`, `1.12 task_status_history`, `1.13 task_attachments`
- `tasks`: `id PK`, `workspace_id`, `wedding_id` (`FK → weddings`), `event_id UUID NULL` (`FK (wedding_id, event_id) → events(wedding_id, id)`), `family_id UUID NULL` (`FK (wedding_id, family_id) → families(wedding_id, id)`), `vendor_assignment_id UUID NULL` *(FK added in Ph7 `0008`)*, `title VARCHAR(200) NOT NULL`, `description TEXT NULL`, `priority VARCHAR(15) CHECK (IN ('LOW','MEDIUM','HIGH','URGENT'))`, `status VARCHAR(20) CHECK (IN ('NOT_STARTED','IN_PROGRESS','BLOCKED','COMPLETED','CANCELLED'))`, `due_at TIMESTAMPTZ NULL`, `visibility VARCHAR(25) DEFAULT 'WEDDING_SHARED'`, `version INTEGER NOT NULL DEFAULT 1`, `created_by_user_id FK → users(id)`, `created_at`, `updated_at`. Candidate key: `UNIQUE (wedding_id, id)`.
- `task_assignments`: `id PK`, `workspace_id`, `wedding_id`, `task_id` (`FK (wedding_id, task_id)`), `assignee_user_id FK → users(id)`, `assigned_by_user_id`, `status CHECK (IN ('ACTIVE','REMOVED'))`, `assigned_at`, `removed_at`. Partial unique `(task_id, assignee_user_id) WHERE status='ACTIVE'`.
- `task_dependencies`: `id PK`, `workspace_id`, `wedding_id`, `task_id`, `depends_on_task_id`, both comp FKs to `tasks(wedding_id, id)`, `CHECK (task_id <> depends_on_task_id)`, `UNIQUE (task_id, depends_on_task_id)`. *(Service checks acyclic DAG before insert.)*
- `task_comments`: `id PK`, `workspace_id`, `wedding_id`, `task_id`, `author_user_id FK → users(id)`, `body TEXT NOT NULL`, `created_at`, `updated_at`, `deleted_at`.
- `task_status_history`: append-only (`id PK`, `wedding_id`, `task_id`, `previous_status`, `new_status`, `actor_user_id`, `reason`, `occurred_at`).
- `task_attachments`: `id PK`, `workspace_id`, `wedding_id`, `task_id` (`FK (wedding_id, task_id)`), `media_asset_id` (`FK (wedding_id, media_asset_id) → media_assets(wedding_id, id)`), `UNIQUE (task_id, media_asset_id)`, `attached_by_user_id`, `created_at`.

### 1.14 `mmm.checklist_templates` & 1.15 `mmm.checklist_template_items` *(Planner MVP `PRD §25.5`)*
- `checklist_templates`: `id PK`, `planner_org_id UUID NULL FK → planner_organisations(id)`, `workspace_id UUID NULL FK → workspaces(id)`, `title`, `event_type`, `status`, `created_by_user_id`, `created_at`. `CHECK (num_nonnulls(planner_org_id, workspace_id) = 1)`.
- `checklist_template_items`: `id PK`, `template_id FK → checklist_templates(id)`, `title`, `description`, `default_priority`, `offset_days_from_event INTEGER`, `sort_order INTEGER`.

---

## 2. Alterations to Prior Tables
- Add `event_id UUID NULL`, `task_id UUID NULL` + composite FKs to `mmm.role_assignment_scopes` (`0003`) & expand `num_nonnulls` CHECK (`ARCH-DEC-07`).
- Add `FK (logo_media_asset_id)` on `planner_organisations` (`0004`) once `media_assets` exists. *(Requires careful scoping — org logo lives outside a wedding or optional dedicated flag; keep nullable without wedding FK or allow `wedding_id` NULL only if `org_logo`.)*

## 3. Permissions, Concurrency & Test Matrix
- Optimistic concurrency (`version` + `If-Match` → `412`) on `venues`, `events`, `event_schedule_items`, `tasks`.
- `FAM_VIEWER` denied `INTERNAL_OPS` schedules (`PRD §21.12`); task assignment grants zero unrelated wedding permissions (`DB v0.5 §12`).
- **Tests:** Internal edit never mutates `GUEST_FACING` schedule (sets `needs_guest_review`); stale `If-Match` returns `412`; cross-wedding venue/event/task/media FK rejected; task self-dependency rejected; `media_assets` `QUARANTINED` cannot download; DST/UTC/all-day round-trip.
