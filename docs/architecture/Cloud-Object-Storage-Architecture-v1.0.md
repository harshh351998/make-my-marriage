# Make My Marriage — Cloud Object Storage Architecture v1.0

**Prepared:** 2026-12-29  
**Status:** **PROPOSED DESIGN — NOT APPROVED FOR IMPLEMENTATION.**  
**Scope:** Provider-independent file/media storage abstraction supporting **local filesystem (dev)** and **private Amazon S3 (cloud production)**.  
**Hard Constraints:** Zero AWS accounts/buckets/IAM users/keys created now · Zero AWS credentials in code or `.env.example` · **Zero binary file bytes in PostgreSQL** · **Zero permanent private URLs exposed to frontend** · **Zero public access on private wedding media** · Advanced albums & guest uploads remain in **R2 (`PRD §22`)** · No S3 SDK (`boto3`) installed until cloud phase is authorized.

---

## 1. Provider-Independent Storage Abstraction

### 1.1 Interface Contract (Python `Protocol` — Implemented in Phase 5 / Phase 8)
```text
ObjectStorageProvider (Protocol):
  - create_upload_target(object_key, content_type, max_bytes, checksum_sha256, ttl_seconds) -> UploadTarget
  - verify_object(object_key) -> StoredObjectMeta | None   # exists, size_bytes, etag, content_type
  - open_read_stream(object_key) -> BinaryIterator          # backend processing ONLY (quarantine scan/EXIF strip)
  - put_derived_object(object_key, stream, content_type, cache_control) -> StoredObjectMeta
  - copy_object(src_key, dst_key) -> StoredObjectMeta       # quarantine -> clean bucket/prefix promotion
  - create_download_url(object_key, filename_safe, content_disposition, ttl_seconds) -> PresignedDownload
  - delete_object(object_key, version_id=None) -> DeleteResult
  - head_health() -> bool
```

### 1.2 Adapter Responsibilities
| Adapter | Environment | Upload Path | Download Path | Security Rule |
|---|---|---|---|---|
| **`LocalFilesystemStorageAdapter`** | Local dev & tests (₹0, no Docker) | Backend-proxied `PUT /api/v1/media/{asset_id}/upload-local` using HMAC-signed short-lived upload token (prevents path traversal!) | Backend-proxied `GET /api/v1/media/{asset_id}/content?sig=...&exp=...` checking authz + expiry + `realpath` inside root | Reject `..`, symlinks, null bytes, absolute paths; root directory outside `apps/web/public/` and repo |
| **`S3ObjectStorageAdapter`** | Staging / Production *(future, when approved)* | Short-lived S3 presigned `PUT` (exact `Content-Type`, `Content-Length` bounds, optional `x-amz-checksum-sha256`, TTL **5 min**) directly into quarantine prefix | Short-lived S3 presigned `GET` (TTL **2–5 min** for private media, **10 min** max for exports) with `ResponseContentDisposition=attachment` (for docs) and `nosniff` | Uses **IAM Task/Instance Role (IRSA / ECS Task Role / EC2 Role)** — never static long-lived IAM keys in `.env` in production |

*(In-memory fake adapter used for fast unit tests.)*

---

## 2. Bucket Layout & Object-Key Conventions

### 2.1 Private Bucket Topology (Production AWS S3 — Conceptual Only)
- **Bucket 1 — Private Quarantine Bucket** (or strictly isolated `quarantine/` prefix with separate IAM policy): `mmm-<env>-quarantine-<region>` — holds unverified direct uploads; **zero download presigns ever allowed** from quarantine.
- **Bucket 2 — Private Wedding Media Bucket:** `mmm-<env>-media-<region>` — holds verified originals, private derivatives, task/expense/vendor/incident attachments, and short-lived exports. **Block Public Access = ON (all 4 flags).** `ObjectOwnership = BucketOwnerEnforced` (ACLs disabled).
- **Bucket 3 *(Optional, Phase 8+)* — Published Website Public Derivatives:** `mmm-<env>-public-site-<region>` — **only** explicitly published, EXIF/GPS-stripped, virus-scanned public wedding-website images (e.g., cover hero photo). Never stores originals, docs, exports, or guest-private media. *(Alternatively, keep even public derivatives in Bucket 2 served via CloudFront OAC — preferred so **zero** S3 buckets are ever public!)*

### 2.2 Canonical Object Keys (Zero PII, Zero Original Filenames!)
```text
# Quarantine (unverified uploads — auto-expire 24h via lifecycle rule)
quarantine/workspaces/{workspace_id}/weddings/{wedding_id}/{asset_id}/raw

# Verified original (never overwritten, immutable per version)
originals/workspaces/{workspace_id}/weddings/{wedding_id}/{asset_id}/v{version_no}

# Processed derivatives (EXIF/GPS stripped for website/gallery display)
derivatives/workspaces/{workspace_id}/weddings/{wedding_id}/{asset_id}/v{version_no}/{variant}.{ext}
  # variants: thumb_320.webp | preview_1280.webp | display_2560.webp

# Exports (short-lived, auto-deleted by lifecycle + DB job)
exports/workspaces/{workspace_id}/weddings/{wedding_id}/{export_id}/bundle.{ext}
```
- Original user filenames live **only** in PostgreSQL (`original_filename_sanitized`, stripped of path separators & control chars) — **never** in object keys or S3 URLs.

---

## 3. Upload, Validation & Malware Quarantine Flow

1. **Reserve (`POST /api/v1/weddings/{wid}/media/upload-intent`):** FastAPI authenticates & authorizes (`workspace_id`, `wedding_id`, module permission), validates declared MIME, extension allowlist, size limit, and **atomically reserves workspace quota** inside PostgreSQL (`media_upload_reservations` in Ph8; simple size check in Ph5). Inserts `media_assets` row with `status = 'RESERVED'`.
2. **Direct Upload:** Client receives short-lived upload target (5 min TTL) targeting `quarantine/.../{asset_id}/raw` and uploads bytes directly (never streaming large files through FastAPI memory in S3 mode).
3. **Complete (`POST /api/v1/weddings/{wid}/media/{asset_id}/complete`):** Client notifies backend. Backend transitions `RESERVED → VERIFICATION_PENDING` and queues a durable `outbox_events` / `media_processing_jobs` job.
4. **Async Verification Worker (never blocks HTTP thread):**
   - Verifies object exists and actual `size_bytes` matches reservation (refunds quota delta or deletes oversize object).
   - Computes/verifies `SHA-256` checksum (stored as `BYTEA(32)` in PostgreSQL — **no auto-dedupe merge across tenants or users!**).
   - Reads **magic bytes** to verify true file type against allowlist (rejects disguised `.exe`/`.svg`/`.html`/macro-enabled Office files; **SVG forbidden** for uploads due to XSS).
   - Runs malware scan (dev: stub/interface or optional local ClamAV if installed; prod: ClamAV container/worker or AWS GuardDuty Malware Protection for S3 — `DFR-10`).
   - Infected / spoofed / corrupt → transition to **`QUARANTINED`** or **`FAILED_VALIDATION`**, emit security audit event, alert owner, block all download paths, schedule quarantine deletion.
5. **Promote Original:** Clean object copied from `quarantine/` → `originals/.../v{version_no}`, quarantine object deleted, `status → PROCESSING` (images) or `AVAILABLE` (PDF/DOCX/XLSX/CSV).

---

## 4. Download Authorization & Short-Lived Presigned URLs

- **Zero permanent private URLs:** `media_assets` never stores a public URL. Frontend requests `GET /api/v1/media/{asset_id}/download-url` (or `.../derivative/{variant}`).
- FastAPI evaluates **full RBAC+ABAC+tenant+family+parent-entity permission** (`task_attachments`, `financial_documents`, `vendor_documents`, `incident_attachments`, `website_assets`) — **never** trusting `asset_id` alone (`404` anti-enumeration on cross-tenant).
- Checks `status = 'AVAILABLE'` and `deleted_at IS NULL` (never serves `RESERVED`, `QUARANTINED`, or `PENDING_DELETE`).
- Generates short-lived presigned URL (**2–5 min TTL** private media; **≤10 min** exports) with safe `Content-Disposition` (`attachment` for documents/CSV/PDF, `inline` only for raster images) and logs row in `media_access_logs` (Ph8+; audit event for sensitive finance/medical incident downloads in Ph5/7/10).
- **Caching caveat:** Do **not** cache presigned URLs in shared CDN caches or Redis keys shared across users (`Cache-Control: private, no-store`).

---

## 5. Image Processing, Originals vs Public Derivatives & EXIF/GPS Stripping

- **Originals (`originals/`):** Stored **unmodified** (private bucket only, owner/authorised download only, never embedded directly on public wedding website).
- **Derivatives (`derivatives/`):** Generated asynchronously by Python worker (Pillow/libvips — no C library needed until Ph8 implementation):
  - Decode with pixel-bomb limits (**max 12,000 × 12,000 px / 40 MP** per `DB Design v0.5 §15.3`).
  - **Mandatory EXIF, GPS, IPTC, XMP, and camera-serial stripping** on **all** display derivatives (`auto-orient` from EXIF Orientation tag first, then drop all metadata segments before re-encoding to WebP/JPEG).
  - Generate `thumb_320`, `preview_1280`, `display_2560` (never upscale).
  - Record checksum, dimensions, byte size, and `exif_stripped = TRUE` in `media_asset_versions`.
- **Public website rule:** Public SSR pages **must** enforce `exif_stripped = TRUE AND visibility = 'PUBLIC_PUBLISHED' AND scan_status = 'CLEAN'`. Serving an original directly on a public website route is forbidden by backend guard.

---

## 6. Retryable Processing, Two-Phase Deletion, Versioning & Lifecycle

- **Processing jobs (`media_processing_jobs`):** Backed by PostgreSQL durable queue (leased, `attempt_count`, max 3 retries w/ exponential backoff, dead-letter on permanent decode/scan errors, idempotent per `(asset_id, version_no, job_type)`).
- **Two-phase deletion (`media_deletion_jobs`):**
  1. Check references (`task_attachments`, `financial_documents`, `vendor_documents`, `incident_attachments`, `website_assets`, `legal_holds`). Block hard deletion if under legal hold or mandatory retention (`DFR-06`).
  2. Mark `media_assets.status = 'PENDING_DELETE'` + `deleted_at` (immediately stops all downloads) inside DB transaction.
  3. Worker deletes derivatives + originals (and S3 version IDs where retention allows) idempotently, handles `404 NoSuchKey` as success, then marks `DELETED` & updates `media_storage_usage`.
  4. Periodic orphan-reconciliation job scans `quarantine/` (>24h) and compares unreferenced keys.
- **S3 Versioning & Lifecycle Policies (Conceptual Cloud Spec):**
  - Enable **S3 Versioning** on `media` bucket (protects against accidental overwrite/delete).
  - `quarantine/` prefix: expire **1 day** after upload; abort incomplete multipart uploads after **1 day**.
  - `exports/` prefix: expire **7 days** after creation (aligns with short-lived export policy, configurable under `DFR-06`).
  - Noncurrent versions: transition to Standard-IA after 30 days, expire after retention window approved under `DFR-06` (no invented legal duration).
  - Deletion vs backups/versioning: Privacy erasure (`PRD §27.7`) must delete noncurrent versions or apply approved crypto-shredding/legal-retention note.

---

## 7. Workspace-Level Quotas & Usage Tracking

- **Authoritative ledger:** `media_storage_usage` (per `workspace_id` + `wedding_id`, tracking `originals_bytes`, `derivatives_bytes`, `documents_bytes`, `temp_quarantine_bytes`, `reserved_bytes`, `asset_count`).
- **Proposed starting defaults (`DB Design v0.5 §15.3` — subject to `DFR-10` approval):** `10 GB` originals/wedding · `20 MB`/image · `25 MB` PDF / `15 MB` DOCX/XLSX / `10 MB` CSV · `1,000` gallery images/wedding (R2).
- **Atomic reservation:** Quota reservation runs under `SELECT ... FOR UPDATE` on the workspace usage row so concurrent uploads cannot exceed quota. Expired `RESERVED` holds are released automatically by cleanup job.

---

## 8. Encryption, IAM Least-Privilege & Audit Logging

- **Encryption:** TLS 1.2+ in transit (`aws:SecureTransport = false` explicit Deny bucket policy). At rest: SSE-S3 (AES-256) baseline or **SSE-KMS** (CMK for high-assurance prod / India region `ap-south-1`, `DFR-13`).
- **IAM Least-Privilege (separate runtime vs worker vs admin roles — zero wildcards):**
  - **API role:** `s3:PutObject` on `quarantine/*` only; `s3:GetObject` on `originals/*` & `derivatives/*` & `exports/*` (only to sign presigned URLs); `s3:HeadObject`. **NO `s3:DeleteObject`**, **NO `s3:ListBucket` on entire account**, **NO `s3:PutBucketPolicy`**.
  - **Worker role:** `s3:GetObject`/`s3:DeleteObject` on `quarantine/*`; `s3:PutObject`/`s3:GetObject`/`s3:DeleteObject` on `originals/*`, `derivatives/*`, `exports/*` (scoped to verified jobs).
  - **Bucket Policy:** Deny non-TLS, Deny `s3:PutObject` without encryption header, Block Public Access ON, CloudTrail S3 data events enabled in prod.
- **Audit logging:** Log `UPLOAD_RESERVED`, `UPLOAD_VERIFIED`, `UPLOAD_QUARANTINED`, `DOWNLOAD_URL_ISSUED`, `DERIVATIVE_PUBLISHED`, `DELETE_REQUESTED`, `DELETE_COMPLETED` (user, workspace, wedding, `asset_id`, purpose, outcome — **never** presigned URL query strings, tokens, or credentials!).

---

## 9. Configuration & Local-to-S3 Migration Strategy

### 9.1 Configuration Variables (Placeholder Names Only — Do NOT Add to `.env.example` Yet!)
- `MMM_STORAGE_BACKEND` = `local` *(default)* | `s3`
- `MMM_STORAGE_LOCAL_ROOT` = absolute path outside repo (e.g. `C:\mmm_local_media`)
- `MMM_STORAGE_UPLOAD_TTL_SECONDS` = `300`, `MMM_STORAGE_DOWNLOAD_TTL_SECONDS` = `300`
- *(Future S3 phase only — no static keys in `.env.example`):* `MMM_S3_BUCKET_MEDIA`, `MMM_S3_BUCKET_QUARANTINE`, `MMM_S3_REGION`, `MMM_S3_ENDPOINT_URL` (optional for MinIO/compatible test later), `MMM_S3_KMS_KEY_ID` (optional). Auth via IAM role / AWS default credential chain.

### 9.2 Local-to-S3 Migration Procedure (Future Cutover)
1. Provision private buckets + Block Public Access + KMS + IAM roles + lifecycle rules.
2. Run dry-run inventory script comparing `mmm.media_assets (storage_backend = 'LOCAL')` vs disk files (verify every `checksum_sha256`).
3. Copy each file to identical canonical S3 key with `Content-Type` + checksum verification (`aws s3 cp` or Python worker).
4. Dual-read window: `S3` for new uploads; adapter reads `storage_backend` column per row (`LOCAL` vs `S3`).
5. Flip migrated rows atomically in batches (`storage_backend = 'S3', storage_bucket = ...`) only after `HEAD` + checksum match.
6. Verify zero `LOCAL` rows remain, keep local backup until post-cutover sign-off, then decommission local root.

### 9.3 Storage Testing Matrix
- Unit: adapter contract tests (in-memory fake + `LocalFilesystemStorageAdapter`), path-traversal rejection (`../`, symlinks, null bytes), MIME spoof rejection (PNG header on `.exe`, SVG rejection), EXIF/GPS strip proof (assert zero GPS tags post-strip), quota reservation math, presigned TTL expiry.
- Integration (Phase 5/8): reserve → upload → verify → download → unauthorized cross-tenant `404` → quarantined block → 2-phase delete → orphan reconciliation.

---

## 10. Minimal Phase 5 `media_assets` vs Full Phase 8 Media/Gallery

| Capability | **Phase 5 (`0005` — Minimal MVP Attachments)** | **Phase 8 (`0009` — Full Media & Website)** | **R2 (`PRD §22` — Deferred)** |
|---|---|---|---|
| Tables | **`media_assets`** (core metadata, `storage_backend`, `object_key`, `checksum_sha256`, `size_bytes`, `mime_type`, `scan_status`, `status`, `deleted_at`) + **`task_attachments`** *(reused by Ph7 `financial_documents`/`vendor_documents` & Ph10 `incident_attachments`)* | Adds `media_asset_versions`, `media_collections`, `media_collection_items`, `media_upload_reservations`, `media_processing_jobs`, `media_moderation_reviews`, `media_access_logs`, `media_deletion_jobs`, `media_storage_usage`, `website_assets` | Event photo albums for guests, guest upload QR links, `gallery_upload_policies`, `gallery_upload_batches`, video wishes, duplicate detection, Moments Studio / Storybook (R3) |
| Upload types | PDF, PNG, JPEG, WebP, DOCX, XLSX, CSV (size/MIME/magic-byte check; local FS adapter) | Adds image derivatives (`320/1280/2560`), EXIF/GPS strip, workspace quota reservation ledger, presigned S3 adapter, 2-phase deletion worker | Guest anonymous/token uploads + moderation queue |
