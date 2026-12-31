# Current Project Status v1.0

**Last Reconciled:** 2026-12-31  
**Repository:** `C:\Make_My_Marriage\make-my-marriage`  
**Status rule:** Strictly distinguishes **Authoritative Current State (2026-12-31)** from the **Historical Audit Snapshot (2026-12-27 / 2026-12-28)**. Marks every verification as **freshly verified (2026-12-31)**, **previously verified (2026-12-30)**, or **unverified** — never inventing results.

---

## 0. Authoritative Current State (2026-12-31)

### 0.1 Source Control & Environment

| Item | Verified State (2026-12-31) | Verification Basis |
| --- | --- | --- |
| **Branch / HEAD** | `main` at `a31e6a0` (`chore: add Phase 1 repository foundation`, 2026-12-26), tracking `origin/main` | Freshly verified (`git branch`, `git log`) |
| **Tracked Modifications** | **23 modified (`M`) + 1 deleted (`D`)** tracked files (`apps/web/src/lib/api.ts` deleted; Stage C/D, F0, F1.0, F1.1, F1.2, F1.2.1, F1.2.2, F1.2.3, Round 1–3 remediations, Playwright, and `minimatch` lockfile changes uncommitted) | Freshly verified (`git status --porcelain`, 2026-12-31) |
| **Untracked Paths** | **129 untracked (`??`) individual files** across `apps/web` (51), `services/api` (36), and `docs/` (42); **0 staged changes** (`153` total working-tree entries) | Freshly verified (`git status --porcelain=v1 -uall`, 2026-12-31) |
| **Local `.env` Files** | `services/api/.env`: **Present** (Git-ignored via `.gitignore:14`; contents never printed in reports). Root `.env`, `apps/web/.env`, `apps/web/.env.local`: **Absent**. | Freshly verified (`git check-ignore`, 2026-12-30) |
| **Docker** | Not installed; not required | Previously verified |
| **PostgreSQL 18.7** | Service on `127.0.0.1:5434`, database `make_my_marriage_dev`, schema `mmm`, owner `mmm_schema_owner`, 7 approved roles, `PUBLIC` revoked, zero permanent `mmm_*` memberships. **Development DB currently at `0002a_email_otp`** (16 tables, 41 `SECURITY DEFINER` funcs incl. 6 OTP RPCs, 12 triggers). **Repository Alembic head is `0002b_harden_auth_locks_acls`** (`<base> -> 0001_identity_auth -> 0002_ws_wedding_family -> 0002a_email_otp -> 0002b_harden_auth_locks_acls`; single head; `0003_authz_core` untouched/reserved). `0002b` is validated on disposable PG `18.7` (**29/29 passed**) and **NOT yet applied to `make_my_marriage_dev`**. PG 14 (`5432`) & PG 19 (`5433`) untouched. | `alembic heads` freshly verified (2026-12-31); `make_my_marriage_dev` `0002a` previously verified; `0002b` disposable `29/29` user-verified (2026-12-30) |

### 0.2 Milestone & Feature Status (Authoritative)

| Milestone / Slice | Status | Verification Summary & Scope |
| --- | --- | --- |
| **Phase 0 — Architecture & Spec Closure** | **Closed for local synthetic-data dev** | `UDR-003` remains **UNRESOLVED** for `M5b` real-data pilot and public production. |
| **Phase 1 — Repository Foundation** | **Complete** | Committed at `a31e6a0`. |
| **Phase 2 — Stage A/B/C/D (`M1` DB Foundation)** | **Complete** | Live disposable-DB `M1` integration tests **19/19 passed** (previously verified); `0001_identity_auth` & `0002_ws_wedding_family` applied to `make_my_marriage_dev`. |
| **F0 — Design System, Shell & Same-Origin Proxy** | **Implemented & verified** | `apps/web/src/components/ui/*`, `AppShell.tsx`, `lib/{server-config,api-client,proxy}.ts`, `server-only` boundary, `docs/ENGINEERING-STANDARD.md`. Tablet (`768px`) header updated `md:` → `lg:` with `whitespace-nowrap` on 2026-12-30. |
| **F1.0 — Backend Security Foundation** | **Accepted with documented debt** | `F10-H1`–`H5`, `M2`–`M5` remediated (previously verified). Debt: `F10-M1`, `F10-L1`, `F10-L2`, `UDR-003`. |
| **F1.1 — Registration & Email Verification** | **FORMALLY ACCEPTED (2026-12-30) — Local Synthetic-Data Dev Only (NOT production approval)** | Backend `/api/v1/auth/{register,email/resend,email/verify}` reusing `0001` RPCs (`argon2-cffi` `RFC_9106_LOW_MEMORY`); live disposable-DB tests **4/4** (previously verified); frontend `/auth/register` & `/auth/verify-email`; real-browser Playwright E2E **1/1 passed** (2026-12-30, isolated FastAPI + PG `18.7`, temp ACL-restricted log deleted, existing verified account untouched). |
| **F1.1 Dependency Remediation (`GHSA-p9q2-3w37-w9wr`)** | **Remediated & Reproducible (2026-12-30)** | Lockfile-only update: `minimatch` `11.0.21 → 11.0.31`, `@isaacs/nonrecursive-glob-match` `1.1.9 → 1.1.14` (`package.json` untouched by fix). Verified in clean isolated `npm ci` copy (`0` vulnerabilities; non-blocking `eslint@9.39.5` deprecation warning). |
| **F1.2 — Login, Sessions, Logout & Password Recovery** | **FORMALLY ACCEPTED (2026-12-30) — Local Synthetic-Data Dev Only (NOT production approval)** | Backend `/api/v1/auth/{login,me,sessions,sessions/{id},logout,logout-all,password/forgot,password/reset}` reusing `0001` RPCs (zero schema/migration changes); `email.py` `#token=` fragment for password reset (F1.1 `?token=` untouched); frontend `/auth/login`, `/auth/forgot-password`, `/auth/reset-password`, `/settings/sessions`, `AuthProvider` (`M-03`, `M-04`, `L-05`). **Final verification (2026-12-30):** Backend Ruff check & format passed (40 files); backend unit tests **121 passed, 1 skipped, 1 warning**; disposable PG `18.7` integration (`test_f1_2_auth_db.py` on `make_my_marriage_test_3d2dd1079234`) **8 passed, 0 failed** (cleanup verified clean); frontend `lint`, `typecheck`, and production `build` passed; frontend unit tests **20 passed**; Next.js `dev`-mode React 19 Strict Mode `#token=` reset test **1 passed** (`H-01`); mocked Playwright E2E **25 passed, 2 intentionally skipped, 0 failed**; post-remediation disposable live-browser E2E (`f1_1_live.spec.ts` + `f1_2_live.spec.ts` against isolated FastAPI `8011` / Next.js `3011` / disposable `make_my_marriage_test_2da73666e8c5`) **2 passed, 0 failed** (`BEFORE_DROP_SCHEMA_CHECK=PASS`, `RESIDUAL_MMM_ROLE_EDGES=[]`, `TEMP_LOGS_REMAINING=0`, `TEST_ENV_VARS_CLEARED=True`). **Not executed:** GitHub Actions / CI has **not** run against these uncommitted changes. |
| **F1.2.1 — Auth UX & Dual Email Verification (Link `#token=` + 6-Digit Email OTP)** | **Implemented & DB-verified (2026-12-30) — Local Synthetic-Data Dev Only (NOT production approval)** | Additive migration `0002a_email_otp` (`mmm.email_otp_challenges` + 6 `SECURITY DEFINER` RPCs owned by `mmm_auth_executor`, `EXECUTE` to `mmm_auth_app` only); `POST /api/v1/auth/email/verify-otp`; HMAC-SHA256 keyed OTP digests (`MMM_OTP_HMAC_KEY`); in-house `Toast`, `OtpInput`, `ResendCountdown`, `maskEmailForDisplay`; UI defects `D-01`–`D-04` fixed & verification UX upgraded (`"Check your inbox."`). **Verification:** live disposable PG `18.7` integration (`test_f1_1`, `test_f1_2`, `test_f1_2_1`) **19/19 passed**; `0002a_email_otp` applied live to `make_my_marriage_dev` (`DEV_MIGRATION_0002A_FINAL_STATUS=PASS`). |
| **F1.2.2 — Email Delivery Foundation & Gmail SMTP Adapter** | **Implemented & offline-tested (2026-12-30) — Live Gmail inbox test NOT executed (NOT production approval)** | Provider-neutral `EmailSender`, `AuthEmailSender`, `EmailMessage`, `EmailDeliveryResult`, `DeliveryStatus`, `DisabledEmailSender`, `ConsoleDevEmailSender`, `GmailSMTPEmailSender` (stdlib `smtplib`, port `587` STARTTLS, strict TLS, zero silent console fallback), HTML+text brand templates (`#token=` fragments + `html.escape`), `send_email_off_loop()`, safe post-commit outcome logging (`_log_delivery_outcome`). Real Gmail SMTP delivery has **not** been executed or claimed working. |
| **F1.2.3 — Brevo Transactional Email API Adapter** | **Implemented, offline-tested & smoke-verified (2026-12-30) — Local Dev Only (NOT production approval)** | `BrevoEmailSender` (stdlib HTTPS `POST /v3/smtp/email`, strict TLS, redirects disabled, bounded 4 KB response read, requires valid `2xx` JSON + non-empty `messageId`, zero auto-retry, ambiguous outcomes marked `retryable=False`), provider-neutral `MMM_EMAIL_TIMEOUT_SECONDS`, Brevo key/header/body redaction in `logging.py`. **Live isolated smoke test (`f123-0b225c27`):** `HTTP 201`, `ACCEPTED_FOR_DELIVERY`, `MESSAGE_ID_PRESENT=True`, `TEMP_ENV_VARS_CLEARED=True`, and manual receipt confirmed directly in **Inbox** (via Brevo's `*.brevosend.com` rewrite). Local `services/api/.env` updated to `MMM_EMAIL_ADAPTER=brevo` (`OVERALL=PASS` read-only pre-flight) and fresh `create_app()` lifespan probe confirmed `BrevoEmailSender` loaded with `MMM_DEV_EMAIL_SINK_ENABLED=false` across `POST /register`, `POST /email/resend`, and `POST /password/forgot`. **Not yet recorded:** live end-to-end HTTP registration OTP email send via Brevo. Pending for production: custom domain SPF/DKIM/DMARC, bounce/complaint webhooks. |
| **Release Remediation Round 1 (2026-12-30)** | **Complete — Validated offline** | Removed duplicated 281-line `BrevoEmailSender` block in `app/core/email.py`, wrapped `E501` lines in `0002a_foundation_email_otp.py`, cleared predictable placeholder DB passwords in `services/api/.env.example`, updated obsolete F0 homepage copy on `/` (`page.tsx`, `ArchConceptCard.tsx`, `PrimitivePreviewForm.tsx`), and reconciled this status document. |
| **Release Remediation Round 2 (2026-12-30)** | **Complete — Validated offline (NOT production approval)** | Remediated **H-2** (`InMemoryRateLimiter` per-scope key cap `max_keys_per_scope=50`, outer per-IP buckets `auth_ip_rate_limit_max=30/900s`, SHA-256 email key hashing), **H-5** (`Cache-Control: no-store` + `Pragma: no-cache` on `/api/v1/auth/*` in both FastAPI & Next.js proxy; non-auth caching untouched), and **H-6** (`apps/web/src/lib/security-headers.mjs`: production CSP without `'unsafe-eval'`, HTTPS-only HSTS & `upgrade-insecure-requests`). Regression tests added in `test_round2_security_fixes.py` (3) and `security-headers.test.mjs` (6). **H-4 / `F10-M1`** documented only (edge reverse proxy required for deployment). |
| **Release Remediation Round 3 — `0002b_harden_auth_locks_acls` (2026-12-30)** | **Implemented & disposable-DB verified (29/29 passed) — NOT yet applied to `make_my_marriage_dev`** | Forward-only migration `0002b_harden_auth_locks_acls` (`down_revision = "0002a_email_otp"`, single Alembic head; `0003_authz_core` untouched/reserved): **H-3** replaces `mmm.revoke_user_session(BYTEA, UUID)` and `mmm.revoke_all_user_sessions(BYTEA)` with user-row-first deterministic locking (`mmm.users FOR UPDATE -> user_sessions ORDER BY id ASC FOR UPDATE`) via `SET LOCAL ROLE mmm_auth_executor` / `SET LOCAL ROLE mmm_schema_owner`; **M-2** revokes direct `EXECUTE` from `mmm_auth_app` on the 3 superseded `0001` single-channel verification RPCs without dropping them (preserving internal `mmm_auth_executor` wrapper calls). **Live disposable PG `18.7` validation (2026-12-30):** **29/29 passed** (pre-`0002b` `40P01` deadlock repro, 5 post-`0002b` barrier concurrency scenarios with zero deadlocks/timeouts, `aclexplode()` OID `0` `PUBLIC` checks, `42501` direct legacy denial, internal wrapper check, `0002a → 0002b → 0002a → 0002b` round-trip); cleanup verified `0` residual test DBs, sessions, and `pg_auth_members` edges. |
| **Final Pre-Push Validation (2026-12-31)** | **All local checks & dependency audits passed (`0` vulnerabilities)** | Backend: `alembic heads` = `0002b_harden_auth_locks_acls (head)`, `uv run ruff check .` pass, `uv run ruff format --check .` pass (`48` files), `pytest 9.2.0` (`tests/unit tests/integration`) **`172 passed, 49 skipped, 1 warning`** (1 external runner + 48 live DB tests skipped offline). Python dependency audit (`uvx pip-audit`): **`No known vulnerabilities found`** (`pytest` upgraded `8.4.2 → 9.2.0`, resolving `PYSEC-2026-1845` / `CVE-2025-71176`; zero unrelated packages upgraded). Frontend: `npm run lint` pass, `npm run typecheck` pass, `npm test` **`27 passed, 0 failed`**, `npm run build` pass (`9/9` routes), `npm audit` **`0 vulnerabilities`**, mocked Playwright E2E against `next start` **`25 passed, 2 intentionally skipped, 0 failed`**. **Not executed:** GitHub Actions CI has **not** run against these uncommitted changes. |
| **Other Product Modules (Workspaces, Weddings, Events, Guests, RSVP, Finance, Media, Website, Worker)** | **Not Started (0% implemented)** | Database foundation (`0002`) exists; no product APIs or UI yet. |

### 0.3 Preserved Technical Debt & Warnings
- **Verification link transport (updated F1.2.1):** Email verification and password-reset links now both use `#token=...` URL fragments (keeping tokens out of HTTP GET request lines and proxy logs) with `Referrer-Policy: no-referrer` and immediate `history.replaceState` stripping.
- **`F10-M1` / H-4:** Trusted edge proxy required for reliable per-client IP rate limiting behind Next.js Route Handlers.
- **`F10-L1`:** Stateless double-submit CSRF (evaluate session-bound HMAC before public production).
- **`F10-L2`:** Development-only cookie configuration (`Secure` disabled on `http://localhost`).
- **`L-06`:** `POST /api/v1/auth/logout` requires double-submit CSRF whenever a session cookie is present (even if stale) to prevent forced-logout CSRF (accepted trade-off).
- **`L-07`:** `POST /api/v1/auth/password/reset` reuses `login_rate_limit_max` per IP (`5 / 15m`) for local dev; trusted edge proxy (`F10-M1`) remains required before pilot/production (accepted trade-off).
- **Resolved in Rounds 2–3 & Pre-Push Audit (for traceability):** **H-2** (single-IP rate-limit exhaustion), **H-5** (auth `Cache-Control: no-store`), **H-6** (baseline CSP & HTTPS-only HSTS); **H-3** (`0001` session-revocation deadlock) & **M-2** (legacy `0001` RPC grants) resolved in `0002b_harden_auth_locks_acls` and validated on disposable PG `18.7` (**pending separate approval to apply to `make_my_marriage_dev`**); **`PYSEC-2026-1845` / `CVE-2025-71176`** resolved via targeted dev-dependency upgrade `pytest 8.4.2 → 9.2.0` (`uvx pip-audit`: `No known vulnerabilities found`).
- **Open pre-staging / production backlog (NOT production approval):**
  - Distributed Redis rate limiter (process-local `InMemoryRateLimiter` is single-process only; not multi-worker/production protection).
  - Nonce-based CSP `script-src` (currently `'unsafe-inline'` for static Next.js App Router pages).
  - Synchronous inline email delivery timing side-channel (queue/outbox worker needed before production).
  - Missing FastAPI body-size limits / DTO `max_length` on `password`/`confirm_password`/`new_password`, PostgreSQL TLS `sslmode` enforcement, blocking `gmail_smtp` in `staging`/`production`, logging redaction regex gaps (JSON-quoted keys, multi-word passphrases, prefixed URL tokens), and Unicode `\d`/trailing `\n` regex tightening.
  - `GmailSMTPEmailSender` partial-refusal dict check, Brevo custom sending domain (SPF/DKIM/DMARC), and bounce/complaint webhooks.
  - Frontend polish items (`OtpInput` filled-box overwrite/sparse collapse, `ResendCountdown` initial-mount announcement/375px wrap, page-level `<h1>` headings, `Retry-After` parsing, `AppShell` non-401 logout error surfacing, `next/font/local` for offline builds).
- **`UDR-003`:** Same-process dual DB credentials (`mmm_app` + `mmm_auth_app`) approved for **local synthetic-data development ONLY**. None of F1.1, F1.2, F1.2.1, F1.2.2, F1.2.3, Round 2, or `0002b` constitutes production approval.
- **Warnings:** Node `MODULE_TYPELESS_PACKAGE_JSON` warning on `apps/web` `npm test` (freshly observed 2026-12-31); local Windows NTFS ACL `PytestCacheWarning` (`WinError 5`) on `services/api/.pytest_cache`; non-blocking `eslint@9.39.5` deprecation warning observed during isolated `npm ci`.
- **CI status:** GitHub Actions CI has **not** been executed for the uncommitted changes in this working tree.
- **Accessibility note:** Automated Playwright checks are **not** a formal WCAG compliance audit.

---

# Historical Audit Snapshot (2026-12-27; Stage B & C Addenda 2026-12-28)

> **Historical record only — superseded by Section 0 above.** Retained intact for audit traceability. Do not read Sections 1–5 below as current state.

**Prepared:** 2026-12-27 (Stage B & Stage C status addendum added 2026-12-28)  
**Repository:** `C:\Make_My_Marriage\make-my-marriage`  
**Audit Basis:** Direct inspection of Git state, all source files, CI config, local validation command executions, and documentation under `docs/`.  
**Status rule:** Strictly distinguishes **Implemented**, **Partially Implemented**, **Planned / Designed**, and **Not Started**. Architecture PDFs and markdown drafts are **never** counted as working software.

---

## 1. Source Control & Environment State

| Item | Verified State |
|---|---|
| **Branch** | `main`, up to date with `origin/main` (`https://github.com/harshh351998/make-my-marriage.git`) |
| **Latest Commit** | `a31e6a0` (`a31e6a0880f0563337ad6d7aa0d2d91a701a5b98`) — `chore: add Phase 1 repository foundation` (2026-12-26, 32 files, 8,280 insertions) |
| **Tracked Modifications** | None |
| **Untracked Files** | `docs/` (all 8 source PDFs, `Publication Copy Sanitisation Proposal - Draft.md`, and `docs/architecture/` review drafts — plus the 4 audit deliverables created in this audit) |
| **Local `.env` Files** | **None exist** anywhere in repo root, `apps/web/`, or `services/api/`. Only `.env.example` templates are present. |
| **Local Tooling (ignored)** | `.tools/uv/bin/uv.exe` (`0.14.0`), `services/api/.venv/` (Python `3.12.4`), `apps/web/node_modules/` (Node `26.13.1`, npm `11.20.0`), `apps/web/.next/`, `apps/web/tsconfig.tsbuildinfo`, `.ruff_cache/`, `.pytest_cache/` (note: ACL `Permission denied` writing cache) |
| **Docker** | Absent from repository and CI; not installed; not required |
| **PostgreSQL 18.7** | **Stage B Complete (2026-12-28).** Windows service `postgresql-x64-18` (PG `18.7`) bound to `127.0.0.1:5434`. PG 14 (`5432`) and PG 19 (`5433`) remain untouched. User-supplied pgAdmin verification confirmed: database `make_my_marriage_dev` owned by `mmm_schema_owner`; schema `mmm` owned by `mmm_schema_owner`; all 7 approved roles present; effective runtime permissions verified; `PUBLIC` ACLs verified (`pg_database.datacl` / `pg_namespace.nspacl`); zero permanent `mmm_*` role memberships. No tables, functions, or Alembic migrations exist yet. |

---

## 2. Safe Local Validation Results (Genuinely Executed 2026-12-27)

No packages were installed, upgraded, or removed. No database or external service was contacted.

### Backend (`services/api`)
- Tooling: `..\..\.tools\uv\bin\uv.exe` (`uv 0.14.0`), Python `3.12.4`, `pytest 8.4.2`, `pluggy 1.7.0`, `anyio 4.16.0`

| Command | Exit | Duration | Actual Output Summary |
|---|---:|---:|---|
| `uv run ruff check .` | `0` | <15s total | `All checks passed!` |
| `uv run ruff format --check .` | `0` | <15s total | `12 files already formatted` |
| `uv run pytest` | `0` | `2.82s` | `13 passed, 1 warning in 2.82s` (`test_config.py`: 7, `test_database.py`: 1, `test_health.py`: 5). Warning: `PytestCacheWarning` — `[Errno 13] Permission denied` writing `services/api/.pytest_cache/v/cache/nodeids` (non-failing local ACL issue). |

### Frontend (`apps/web`)
- Tooling: Node `v26.13.1`, npm `11.20.0`, Next.js `16.5.2` (Turbopack), React `19.3.1`, TypeScript `6.0.3`, ESLint `9.x`

| Command | Exit | Duration | Actual Output Summary |
|---|---:|---:|---|
| `npm run lint` | `0` | <33s total | `eslint .` — clean, 0 errors/warnings |
| `npm run typecheck` | `0` | <33s total | `tsc --noEmit` — clean, 0 errors |
| `npm run build` | `0` | ~2.6s build | Turbopack compiled in `729ms`; TS finished in `1674ms`; static pages generated (`3/3`) in `163ms`. Routes: `/` (static) and `/_not-found` (static). |

*(Note: `npm audit` was **not** re-run in this audit because it requires network access; historical handover reported 0 vulnerabilities.)*

---

## 3. Component-by-Component Implementation Status

| Component / Area | Status | Actual Evidence / File Paths | Missing / Not Started |
|---|---|---|---|
| **Monorepo scaffold & `.gitignore`** | **Implemented** | Root `.gitignore`, `README.md`, `apps/web/`, `services/api/`, `.github/workflows/checks.yml` | Minor `README.md` drift: mentions PG 14 only (omits PG 19), documents only `mmm_app`/`mmm_migrator` (not 5 confirmed / 7 proposed roles), minor duplicated `.env` precedence note (`lines 32–34`). |
| **CI pipeline (GitHub Actions)** | **Implemented (foundation only)** | `.github/workflows/checks.yml` (`windows-latest`; `api`: uv sync, ruff check/format, pytest; `web`: npm ci, lint, typecheck, build) | No PostgreSQL 18.7 integration test job, no OpenAPI diff check, no security/dependency scan, no E2E tests. |
| **Frontend app shell (`apps/web`)** | **Partially Implemented (static shell only)** | `src/app/layout.tsx`, `src/app/page.tsx`, `src/app/globals.css`, `src/lib/api.ts`, `next.config.mjs` (`poweredByHeader: false`), `tsconfig.json`, `eslint.config.mjs` | `getApiBaseUrl()` in `src/lib/api.ts` is unused. No API proxy route handlers, auth pages/forms, session cookies, CSRF handling, dashboard, workspace/wedding UI, guest portal, public website templates, or frontend tests. *(Also: CSS references `"DM Sans"` and `"Playfair Display"` without bundled/next-font loading.)* |
| **Backend app factory & error handling** | **Implemented (foundation only)** | `services/api/app/main.py` (`create_app()`, lifespan engine disposal, `safe_unhandled_errors` middleware returning generic 500 and logging exception type only) | No `/api/v1` router, no CORS middleware (even though `web_origin` is defined in `config.py`), no standard `{success, data, meta}` / `{success, error, meta}` envelopes, no request-ID middleware, no rate limiting, no domain modules. |
| **Health endpoints** | **Implemented** | `GET /health/live` (200 `{"status": "ok"}`) and `GET /health/ready` (`SELECT 1`, generic 503 when unconfigured or DB fails) in `services/api/app/main.py` | Readiness does not verify Alembic schema revision (explicitly documented in `README.md`). |
| **Runtime, auth & migration DB config** | **Implemented (Stage C, 2026-12-28)** | `app/core/config.py` (`Settings`, `MMM_*`, `mmm_app`), `app/core/auth_config.py` (`AuthSettings`, `MMM_AUTH_*`, `mmm_auth_app`), `app/core/migration_config.py` (`MigrationSettings`, `MMM_MIGRATION_*`, fails closed without fallback), `app/core/database.py` (separate sync SQLAlchemy engines & session factories with distinct `application_name` values). All three default to `127.0.0.1:5434` and `make_my_marriage_dev`, with disallowed-role validators. | Local ignored `services/api/.env` not yet populated by user. No transaction-scoped actor/session helper yet (Stage D / Phase 3). Separate pools provide credential separation only, not OS process isolation (`UDR-003`). |
| **SQLAlchemy models (`app/db/`)** | **Not Started** | `services/api/app/db/base.py` contains only empty `class Base(DeclarativeBase): pass` | Zero ORM models exist. |
| **Alembic migrations** | **Partially Implemented (config only)** | `services/api/alembic.ini` (placeholder URL), `services/api/alembic/env.py` (uses `MigrationSettings` & `Base.metadata`), `alembic/versions/.gitkeep` | Zero migration revisions. No `session_user`/`current_user` `SET ROLE mmm_schema_owner` guards. No bootstrap or temporary elevation scripts/runbook. |
| **Authentication & sessions** | **Not Started** | Designed only in PDFs & `PDD v0.9` | No password hashing (Argon2id), no `secrets` token service, no cookie/CSRF/session middleware, no email verification or password reset, no local SMTP capture sink. |
| **Authorization (RBAC + ABAC)** | **Not Started** | Designed in `RPM v1.1` & `PC v1.0` | No policy evaluator, no permission constants/tables, no field projection, no endpoint-to-permission mapping (`PC v1.0 §16` Pending). |
| **Workspace, Wedding & Family modules** | **Not Started** | Designed in PDFs & `PDD v0.9` | No models, functions, services, or routes. |
| **Core Planning (Events, Tasks, Schedules)** | **Not Started** | Designed in `PRD v1.2`, `HLD v1.3`, `DB Design v0.5`, `API Design v1.0` | No code. |
| **Guests, Households, Invitations & Hybrid RSVP** | **Not Started** | Designed in PDFs | No code. |
| **Finance, Contributions, Vendors & Catering** | **Not Started** | Designed in `PRD v1.2`, `HLD v1.3`, `DB Design v0.5` | No physical DB DDL, API spec, or code. |
| **Website, Guest Portal & Media/Livestream** | **Not Started** | Designed in `PRD v1.2`, `HLD v1.3`, `DB Design v0.5` | No physical DB DDL, API spec, storage adapter, or code. |
| **Communications, Announcements & Outbox Worker** | **Not Started** | Designed in `PRD v1.2`, `HLD v1.3`, `DB Design v0.5` | No worker process, outbox tables, provider adapters, or code. |
| **Wedding-Day Operations, Check-in & Incidents** | **Not Started** | Designed in `PRD v1.2`, `HLD v1.3`, `DB Design v0.5` | No physical DB DDL, API spec, or code. |
| **AI integration (`MockAIProvider`)** | **Not Started (Deferred)** | Designed conceptually in `HLD v1.3 §22`, `SDD v1.3 §20` | No code. |
| **Mobile client (React Native + Expo)** | **Not Started (Deferred)** | Planned in `HLD v1.3`, `SDD v1.3`, `DB Design v0.5` | No directory or code. |
| **Unit tests (backend)** | **Implemented (foundation only)** | `services/api/tests/unit/test_config.py` (7), `test_database.py` (1), `test_health.py` (5) — **13/13 pass** | Zero domain/auth/authz/API tests. |
| **PostgreSQL integration & concurrency tests** | **Not Started** | Planned in `DBADR-012` & `PDD v0.9 §11` | No disposable PG 18.7 fixture, role/grant negative tests, deferred trigger tests, or two-session race tests. |
| **Frontend tests** | **Not Started** | None | Only ESLint, `tsc --noEmit`, and `next build`. |
| **Architecture & design documentation** | **Substantial (unreconciled until this audit)** | 8 PDFs (303 pp.), `DBADR v1.0–v1.1`, `PDD v0.4–v0.9`, Sanitisation Proposal, plus these 4 audit docs | Untracked in Git. Two historical docs (`Repository Foundation Plan v2.2`, `Corrected P0 Database Design v2.0`) missing/unrecovered. No approved `Physical Database Design v1.0` or `Database Bootstrap & Migration Spec v1.0` yet. |

---

## 4. Environment Variable Usage Inventory

| Variable | Defined In | Read By | Secret? | Notes |
|---|---|---|---|---|
| `MMM_APP_ENV` | `config.py` default `"development"` | FastAPI `Settings` | No | Not listed in `.env.example` |
| `MMM_API_HOST` | `config.py` default `"127.0.0.1"` | FastAPI `Settings` | No | Not listed in `.env.example` |
| `MMM_API_PORT` | `config.py` default `8000` | FastAPI `Settings` | No | Not listed in `.env.example` |
| `MMM_DB_HOST` | `.env.example` (`localhost`) | FastAPI `Settings` | No | Shared root default |
| `MMM_DB_PORT` | `.env.example` (`5434`) | FastAPI `Settings` | No | Confirmed target port; server config file not directly readable without admin ACL |
| `MMM_DB_NAME` | `.env.example` (`make_my_marriage_dev`) | FastAPI `Settings` | No | Project dev database name |
| `MMM_DB_USER` | `.env.example` (`mmm_app`) | FastAPI `Settings` | No | Runtime role only |
| `MMM_DB_PASSWORD` | `services/api/.env.example` (placeholder) | FastAPI `Settings` (`SecretStr`) | **Yes** | Absent locally |
| `MMM_WEB_ORIGIN` | `.env.example` (`http://localhost:3000`) | FastAPI `Settings` | No | Parsed, not yet wired into CORS |
| `MMM_MIGRATION_DB_HOST` | `services/api/.env.example` (`localhost`) | Alembic `MigrationSettings` | No | Separate from runtime |
| `MMM_MIGRATION_DB_PORT` | `services/api/.env.example` (`5434`) | Alembic `MigrationSettings` | No | Separate from runtime |
| `MMM_MIGRATION_DB_NAME` | `services/api/.env.example` (`make_my_marriage_dev`) | Alembic `MigrationSettings` | No | Separate from runtime |
| `MMM_MIGRATION_DB_USER` | `services/api/.env.example` (`mmm_migrator`) | Alembic `MigrationSettings` | No | Required; no fallback |
| `MMM_MIGRATION_DB_PASSWORD` | `services/api/.env.example` (placeholder) | Alembic `MigrationSettings` (`SecretStr`) | **Yes** | Required; no fallback; absent locally |
| `API_INTERNAL_BASE_URL` | `apps/web/.env.example` (`http://127.0.0.1:8000`) | Next.js server (`src/lib/api.ts`) | No | Server-only, not `NEXT_PUBLIC_` |

*Note:* If `mmm_auth_app` (`PDB-022`) is approved, a separate `MMM_AUTH_DB_*` config group will need to be added to `services/api/.env.example` and a dedicated settings/engine module (never sharing `MMM_DB_*` or `MMM_MIGRATION_DB_*`).

---

## 5. Summary of True Project Completion

- **Phase 0 (Architecture & Documentation Closure):** **Complete** (pre-DDL blockers closed; `UDR-003` remains unresolved for real-data pilot and public production).
- **Phase 1 (Repository Foundation):** **Complete and verified locally.**
- **Phase 2 — Stage A (PostgreSQL Pre-Flight):** **Complete.**
- **Phase 2 — Stage B (PostgreSQL Bootstrap):** **Complete (2026-12-28).** Verified via user-supplied pgAdmin results: `make_my_marriage_dev` owned by `mmm_schema_owner`, schema `mmm` owned by `mmm_schema_owner`, 7 approved roles, effective runtime permissions, `PUBLIC` ACLs, and zero permanent `mmm_*` role memberships.
- **Phase 2 — Stage C (Local Application Configuration):** **Complete (final audit 2026-12-28).** Separate `Settings`, `AuthSettings`, and `MigrationSettings` defaulting to `127.0.0.1:5434`, separate SQLAlchemy engines/pools (`mmm_app` vs `mmm_auth_app`), self-contained `services/api/.env.example` placeholders, and disallowed-role validators. Local ignored `services/api/.env` awaits local population with Stage B passwords.
- *(Historical snapshot ends here — see **Section 0: Authoritative Current State (2026-12-30)** at the top of this document for current status.)*
