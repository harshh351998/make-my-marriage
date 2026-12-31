# Phase 8 Physical Database Specification v1.0 — Website, Guest Portal & Full Media (`0009_website_portal_media`)

**Prepared:** 2026-12-29  
**Status:** **PROPOSED — NOT APPROVED FOR IMPLEMENTATION.** *(Modular MVP add-on; advanced R2 guest-upload albums remain deferred per `PRD §22`!)*  
**Revision:** `0009_website_portal_media` · **Depends on:** `0005` (`events`, minimal `media_assets`).  
**Pending Decisions:** `DFR-10` (quotas, moderation, malware scanning backend).  
**Deferred:** `website_domain_settings` (custom domains deferred `PRD §34`), R2 guest upload batches/policies, R3 Moments Studio & Storybook, embedded livestream infrastructure (`PRD §20` R2).

---

## 1. Wedding Website & External Livestream Tables (8 Tables)

- **`mmm.website_templates`:** `id PK`, `code VARCHAR(60) UNIQUE` (curated templates only — zero arbitrary JS/HTML!), `name`, `schema_definition JSONB`, `is_active BOOLEAN DEFAULT TRUE`, `created_at`.
- **`mmm.wedding_websites`:** `id PK`, `workspace_id`, `wedding_id` (`FK (workspace_id, wedding_id)` — `UNIQUE (wedding_id)`), `template_id FK → website_templates(id)`, `slug VARCHAR(100) UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9-]{2,98}[a-z0-9]$')`, `status VARCHAR(20) CHECK (IN ('DRAFT','PUBLISHED','UNPUBLISHED'))`, `is_public_indexed BOOLEAN NOT NULL DEFAULT FALSE`, `private_portal_enabled BOOLEAN NOT NULL DEFAULT TRUE`, `published_version_no INTEGER NOT NULL DEFAULT 0`, `theme_config JSONB`, `version INTEGER DEFAULT 1`, `created_at`, `updated_at`.
- **`mmm.website_pages`:** `id PK`, `workspace_id`, `wedding_id`, `website_id FK → wedding_websites(id)`, `page_slug VARCHAR(80)`, `page_type CHECK (IN ('STORY','EVENTS','FAQ','VENUE','TRAVEL_INFO','LIVESTREAM','CONTACTS'))`, `audience CHECK (IN ('PUBLIC','PRIVATE_GUEST_PORTAL'))`, `current_version_no INTEGER DEFAULT 1`, `sort_order INTEGER`, `UNIQUE (website_id, page_slug)`. *(Private pages force `X-Robots-Tag: noindex, nofollow`!)*
- **`mmm.website_page_versions`:** `id PK`, `page_id FK → website_pages(id)`, `version_no INTEGER`, `content_json JSONB NOT NULL` *(sanitised structured blocks — never raw `<script>`!)*, `created_by_user_id`, `created_at`. `UNIQUE (page_id, version_no)`.
- **`mmm.website_publications` (immutable snapshots):** `id PK`, `workspace_id`, `wedding_id`, `website_id`, `version_no INTEGER`, `audience CHECK (IN ('PUBLIC','PRIVATE_GUEST_PORTAL'))`, `published_payload JSONB NOT NULL`, `published_by_user_id FK → users(id)`, `published_at`, `unpublished_at`. `UNIQUE (website_id, audience, version_no)`.
- **`mmm.website_publication_events` *(explicit join — fixes missing cross-module FK!)*:** `id PK`, `workspace_id`, `wedding_id`, `publication_id FK → website_publications(id)`, `event_id` (`FK (wedding_id, event_id) → events(wedding_id, id)`), `audience CHECK (IN ('PUBLIC','PRIVATE_GUEST_PORTAL'))`, `exposed_fields JSONB NOT NULL` *(whitelist: e.g. exclude full address/internal timeline on `PUBLIC`!)*, `UNIQUE (publication_id, event_id)`. **DB Check / Service Rule:** Event with `events.visibility = 'INTERNAL'` **cannot** appear in a `PUBLIC` publication!
- **`mmm.website_assets`:** `id PK`, `workspace_id`, `wedding_id`, `website_id`, `media_asset_id` (`FK (wedding_id, media_asset_id) → media_assets(wedding_id, id)`), `usage_role CHECK (IN ('HERO','STORY_IMAGE','GALLERY_PREVIEW','FAVICON'))`, `alt_text VARCHAR(300)`, `sort_order INTEGER`, `UNIQUE (website_id, media_asset_id, usage_role)`. *(Backend enforces `exif_stripped = TRUE AND scan_status = 'CLEAN'` for `PUBLIC` usage!)*
- **`mmm.livestream_configuration` (`PRD §20` MVP external URL only):** `id PK`, `workspace_id`, `wedding_id`, `event_id` (`FK (wedding_id, event_id)`), `provider VARCHAR(30) CHECK (IN ('YOUTUBE','VIMEO','ZOOM','OTHER'))`, `external_url TEXT NOT NULL CHECK (external_url ~ '^https://')`, `access_note TEXT NULL`, `is_active BOOLEAN DEFAULT TRUE`, `created_at`, `updated_at`. *(Private guest portal only; disclaimer: unlisted link is NOT DRM.)*

---

## 2. Full Media & Derivative Management Tables (9 Tables — Extends Phase 5 `media_assets`)

- **`mmm.media_asset_versions`:** `id PK`, `workspace_id`, `wedding_id`, `media_asset_id` (`FK (wedding_id, media_asset_id)`), `version_no INTEGER`, `variant VARCHAR(30) CHECK (IN ('ORIGINAL','THUMB_320','PREVIEW_1280','DISPLAY_2560'))`, `object_key VARCHAR(500) NOT NULL`, `mime_type VARCHAR(120)`, `size_bytes BIGINT CHECK (> 0)`, `width_px INTEGER NULL`, `height_px INTEGER NULL`, `checksum_sha256 BYTEA CHECK (octet_length = 32)`, `exif_stripped BOOLEAN NOT NULL DEFAULT FALSE`, `created_at`. `UNIQUE (media_asset_id, version_no, variant)`. **Check:** `CHECK (variant = 'ORIGINAL' OR exif_stripped = TRUE)`.
- **`mmm.media_collections`:** `id PK`, `workspace_id`, `wedding_id`, `event_id UUID NULL` (`FK (wedding_id, event_id)`), `title VARCHAR(120)`, `visibility CHECK (IN ('PRIVATE','FAMILY_SCOPED','WEDDING_SHARED','GUEST_PORTAL','PUBLIC_PUBLISHED'))`, `family_id UUID NULL` (`FK (wedding_id, family_id)`), `created_by_user_id`, `created_at`, `updated_at`. Candidate key: `UNIQUE (wedding_id, id)`.
- **`mmm.media_collection_items`:** `collection_id`, `media_asset_id`, `wedding_id` (`FK (wedding_id, collection_id)`, `FK (wedding_id, media_asset_id)`), `caption VARCHAR(500)`, `sort_order INTEGER`, `PK (collection_id, media_asset_id)`. *(Removing from collection never deletes shared asset!)*
- **`mmm.media_upload_reservations`:** `id PK`, `workspace_id`, `wedding_id`, `media_asset_id`, `reserved_bytes BIGINT CHECK (> 0)`, `status CHECK (IN ('ACTIVE','COMMITTED','RELEASED','EXPIRED'))`, `expires_at TIMESTAMPTZ NOT NULL`, `created_at`.
- **`mmm.media_processing_jobs`:** `id PK`, `workspace_id`, `wedding_id`, `media_asset_id`, `job_type CHECK (IN ('VERIFY_AND_SCAN','PROMOTE_ORIGINAL','GENERATE_DERIVATIVES','RECONCILE'))`, `status CHECK (IN ('PENDING','LEASED','SUCCEEDED','FAILED_RETRYABLE','DEAD_LETTER'))`, `attempt_count SMALLINT DEFAULT 0`, `max_attempts SMALLINT DEFAULT 3`, `lease_owner VARCHAR(100) NULL`, `lease_expires_at TIMESTAMPTZ NULL`, `error_code VARCHAR(100) NULL`, `created_at`, `updated_at`.
- **`mmm.media_moderation_reviews`:** `id PK`, `workspace_id`, `wedding_id`, `media_asset_id`, `decision CHECK (IN ('APPROVE','REJECT','QUARANTINE'))`, `reason TEXT`, `reviewed_by_user_id`, `reviewed_at`.
- **`mmm.media_access_logs` (append-only):** `id PK`, `workspace_id`, `wedding_id`, `media_asset_id`, `variant VARCHAR(30)`, `actor_user_id UUID NULL`, `actor_guest_id UUID NULL`, `purpose VARCHAR(40)`, `issued_at TIMESTAMPTZ NOT NULL`. *(Never stores presigned query string or token!)*
- **`mmm.media_deletion_jobs`:** `id PK`, `workspace_id`, `wedding_id`, `media_asset_id`, `status CHECK (IN ('BLOCKED_HOLD','PENDING_DELETE','OBJECTS_DELETED','COMPLETED','FAILED'))`, `requested_by_user_id`, `completed_at`, `created_at`.
- **`mmm.media_storage_usage`:** `workspace_id UUID NOT NULL`, `wedding_id UUID NOT NULL`, `PK (workspace_id, wedding_id)`, `originals_bytes BIGINT DEFAULT 0 CHECK (>= 0)`, `derivatives_bytes BIGINT DEFAULT 0 CHECK (>= 0)`, `documents_bytes BIGINT DEFAULT 0 CHECK (>= 0)`, `reserved_bytes BIGINT DEFAULT 0 CHECK (>= 0)`, `asset_count INTEGER DEFAULT 0 CHECK (>= 0)`, `quota_bytes BIGINT NOT NULL DEFAULT 10737418240` *(10 GB proposed, `DFR-10`)*, `updated_at`.

---

## 3. Prior-Table Alterations & Test Matrix
- Add `media_collection_id UUID NULL` + composite FK to `mmm.role_assignment_scopes` (`0003`) if collection-level delegation is enabled.
- **Tests:** `INTERNAL` event rejected from `PUBLIC` `website_publication_events`; derivative row with `exif_stripped = FALSE` rejected by DB `CHECK`; concurrent upload quota reservations serialize under `FOR UPDATE` without exceeding `quota_bytes`; expired `RESERVED` upload releases bytes; two-phase deletion blocks if `legal_holds` active or referenced by `financial_documents`; public SSR returns zero private addresses or raw S3 URLs.
