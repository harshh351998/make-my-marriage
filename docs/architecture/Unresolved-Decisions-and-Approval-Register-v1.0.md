# Unresolved Decisions and Approval Register v1.0

**Prepared:** 2026-12-27  
**Revised:** 2026-12-27 (targeted Phase 0 consistency closure)  
**Purpose:** Single consolidated decision register reconciling `DBADR-001`–`DBADR-014`, `PDB-001`–`PDB-029`, and open items across all 8 source PDFs.  
**Structure:** Strictly separates (A) Previously confirmed decisions, (B) Closed Phase 0 decision ledger (`UDR-003` real-data/production remains unresolved), (C) Technical proof obligations & engineering defaults, (D) Later-phase deferred decisions, and (E) Documentation & repository hygiene actions.  
**Rule:** Technical facts are separated from design recommendations. Unresolved or deferred items are never silently treated as approved.

---

## A. Previously Confirmed Decisions (Do Not Reopen Unless Changing)

These decisions are already confirmed by the user or project baseline. They are **not** re-queued for approval.

| ID | Confirmed Decision | Source / Evidence |
|---|---|---|
| `CFM-01` | Stack: Next.js + React + TypeScript, Python + FastAPI + Pydantic 2, SQLAlchemy 2.x, Alembic, PostgreSQL 18.7, modular monolith, future React Native + Expo | `HLD v1.3`, `SDD v1.3`, `README.md`, `main` (`a31e6a0`) |
| `CFM-02` | Local environment: Native Windows, PostgreSQL 18.7 on port `5434`, leave PostgreSQL 14 & 19 untouched, **no Docker**, ₹0 additional dev spend target, no Redis/Kafka/RabbitMQ/Kubernetes/microservices | Handover directives + `README.md` (supersedes Docker in `HLD`/`SDD`/`DB Design`) |
| `CFM-03` | Alembic is the sole schema migration authority; **three separate database credentials** are used with distinct responsibilities and limits:<br>• **`mmm_app`** (business runtime): executes approved named business functions only; no auth/history/DDL access.<br>• **`mmm_auth_app`** (authentication runtime): executes named auth/session functions only; no business/history/DDL access or direct `users` `SELECT`.<br>• **`mmm_migrator`** (migration login): Alembic-only DDL via temporary `SET ROLE mmm_schema_owner`; no runtime/business DML.<br>**Important limitation:** Separate database credentials are **NOT** separate OS processes. Under `UDR-003` (local synthetic-data dev only), `mmm_app` and `mmm_auth_app` share the same FastAPI process, so process compromise exposes both. | `README.md`, `config.py`, `migration_config.py`, `alembic/env.py`, `UDR-001`, `UDR-003` |
| `CFM-04` | **Approved seven-role database model:** `mmm_schema_owner`, `mmm_migrator`, `mmm_app`, `mmm_operation_executor`, `mmm_history_writer`, `mmm_auth_app`, and `mmm_auth_executor` (`UDR-001` superseded the original five-role model; implementation proof obligations `TPO-01`/`TPO-03` apply) | `UDR-001` (2026-12-27), superseding `PDD v0.5–v0.9` 5-role baseline and `DBADR v1.1` 4-role wording |
| `CFM-05` | Multiple weddings per workspace; ownership belongs to **workspace**, not individual wedding | `DB Design v0.5 §4.1`, `HLD v1.3 §8`, `PDD v0.5–v0.9` (supersedes `"wedding workspace"` 1:1 phrasing in `PRD`/`RPM`/`PC`) |
| `CFM-06` | Active workspace has exact 1 active owner via a **nullable-in-transaction** `workspaces.current_owner_membership_id` pointer, composite FK, and **deferred owner validation** at commit; initial workspace + owner membership + history creation are atomic | `DBADR-001`, `PDD v0.4–v0.9` *(confirmed direction; exact inactive-workspace policy split out as `UDR-008a`)* |
| `CFM-07` | Suspending or ending the pointed-to current owner membership while workspace is `ACTIVE` is **blocked** | `PDD v0.5–v0.9` (`PDB-002`) |
| `CFM-08` | **Ownership-transfer acceptance is already deferred** from the initial release. Removed from pending approvals; `API-Foundation-Contract-v1.1.md` must omit `POST /workspaces/{id}/ownership-transfer` to align | `DBADR-002`, `PDD v0.5–v0.9`, user review 2026-12-27 *(formerly `UDR-013`)* |
| `CFM-09` | **Open membership-period policy confirmed:** `ACTIVE` and `SUSPENDED` are both open periods (`UNIQUE (workspace_id, user_id) WHERE status IN ('ACTIVE', 'SUSPENDED')`); `ENDED` is terminal; rejoining after `ENDED` creates a new membership row/period | `DBADR-003`, `PDD v0.6–v0.9` (`PDB-015`), user review 2026-12-27 *(formerly `UDR-007`)* |
| `CFM-10` | Active wedding has exact 1 active `BRIDE` and 1 active `GROOM` family (deferred enforcement); atomic creation; no auto-created family memberships or private grants | `DBADR-004`, `PDD v0.5–v0.9` *(confirmed direction; archive/reactivation rules split out as `UDR-008b`)* |
| `CFM-11` | `family_memberships` references exact same-user `workspace_membership_id` period (composite FK relationship **confirmed**). **Paired with approved `DFR-15` Option C (2026-12-28):** when a non-owner workspace membership becomes `ENDED`, linked `family_memberships` rows remain `ACTIVE` (no automatic `ENDED` transition, no `WORKSPACE_MEMBERSHIP_ENDED` event); effective access is disabled because `wm.status <> 'ACTIVE'`. Partial unique index updated to `UNIQUE (family_id, workspace_membership_id) WHERE status = 'ACTIVE'`. Direct family-membership termination remains **deferred**. | `PDD v0.5–v0.9` (`PDB-004` relationship); **`DFR-15` Option C explicitly approved 2026-12-28** |
| `CFM-12` | Email verification is required **before workspace creation**, with a local dev sink (no paid email in dev) | `DBADR-011`, `PDD v0.5–v0.9` |
| `CFM-13` | Protected append-only history (no direct runtime DML); PostgreSQL integration, rollback & two-session concurrency testing required on disposable DB (never `make_my_marriage_dev`) | `DBADR-007`, `DBADR-012`, `PDD v0.5–v0.9` |
| `CFM-14` | Dual-family membership allowed and independent; identity-level financial self-approval ban | `RPM v1.1 §22` (p. 22: `Decided` / `Required`) |

---

## B. Closed Phase 0 Decision Ledger (`UDR-003` Real-Data/Prod Remains Unresolved)

### Approval Status Summary (Updated 2026-12-27)

| ID | Decision | Recorded Status |
|---|---|---|
| `UDR-001` | 7-role DB split (`+mmm_auth_app`, `+mmm_auth_executor`) | **Approved with implementation proof obligations** (`TPO-01`, `TPO-03`) |
| `UDR-002` | Python `secrets.token_bytes(32)` + 32-byte `BYTEA` SHA-256 (no `pgcrypto`) | **Approved** |
| `UDR-003` | Same-process FastAPI dual credentials (`mmm_app` + `mmm_auth_app`) | **Local synthetic-data development ONLY; real-data pilot (`M5b`) & public production remain UNRESOLVED** |
| `UDR-004` | Session-digest actor derivation + protected `operation_contexts` | **Architecture direction approved; proof tests mandatory** (`TPO-03`, `TPO-05`) |
| `UDR-005` | 5-state account lifecycle & `credential_version` | **Approved** (session invalidation, `credential_version` increments, reactivation requiring fresh login, generic HTTP `202` verification resend, and password-reset restrictions) |
| `UDR-006` | Web cookie-only MVP (mobile refresh tokens deferred to Phase 12) | **Approved** |
| `UDR-008a` | Inactive-workspace owner policy (`NULL` allowed when inactive; valid active owner on reactivation) | **Approved** |
| `UDR-008b` | Wedding archive/reactivation rules (archive preserves families; reactivation enforces 1+1 active `BRIDE`/`GROOM`) | **Approved** |
| `UDR-012` | Permission-policy conflicts, Financial Approver, `*.create` policies & Phase 3–4 route map | **Approved** (all 13 explicit sub-decisions applied 2026-12-27; mirrored in `docs/architecture/Permission-Catalogue-v1.1.md`) |

*Note: `UDR-007` and `UDR-013` are in Section A (`CFM-09`, `CFM-08`). `UDR-015` is in Section E (`HYG-01`).*

### B.1 Security & Authentication Boundary Decisions (`UDR-001`–`UDR-004`)

#### `UDR-001` — Add `mmm_auth_app` and `mmm_auth_executor` (7-role model) — **APPROVED (with proof obligations)**
*Cross-ref: `PDB-022`, `PDB-028`.*

- **Credential separation vs. process isolation (critical distinction):** Adding `mmm_auth_app` (LOGIN) and `mmm_auth_executor` (NOLOGIN) creates **database credential and privilege separation**. It does **not** create OS process isolation. Two separate SQLAlchemy connection pools inside the same FastAPI process still share memory, environment variables, and request contexts (`UDR-003` addresses the process boundary separately).
- **What the 7-role model protects against:**
  - Theft or misuse of the `mmm_app` database credential *alone* (e.g., leaked business-pool credential, read-only SQL exposure, or compromised business-only worker if separated later): `mmm_app` cannot execute auth functions, read `password_hash`, mint/rotate/revoke sessions, reset passwords, verify emails, or write protected history.
  - Privilege union inside PostgreSQL: PostgreSQL does not sandbox `SECURITY DEFINER` functions owned by the same role. Moving auth functions off `mmm_operation_executor` onto `mmm_auth_executor` prevents a bug in a business function from directly querying `users.password_hash`, `user_sessions`, or challenge tables.
  - Accidental cross-calling by developers or ORM queries inside business modules.
- **What the 7-role model does NOT protect against:**
  - A compromised FastAPI process holding both `mmm_app` and `mmm_auth_app` credentials (attacker reads both).
  - A stolen `mmm_auth_app` credential (attacker can invoke all granted auth functions, bypass API rate limits, enumerate credentials via `lookup_login_credential`, and submit chosen digests/verified user IDs to `create_user_session`).
  - A separately stolen live user session cookie/bearer (replayable until expiry or revocation).
  - Compromise of `mmm_migrator` during an elevation window, or a PostgreSQL superuser/admin.
- **Decision recorded (2026-12-27):** **Approved with implementation proof obligations** (`TPO-01` catalog/ACL/revocation proof & `TPO-03` negative direct-SQL tests in disposable PG 18.7).

#### `UDR-002` — Token generation, canonical digest representation & Python `secrets` + SHA-256 — **APPROVED**
*Cross-ref: `PDB-027`.*

- **Technical facts:** PostgreSQL 18.7 has `pgcrypto` v1.4 files on disk (catalog enablement in `make_my_marriage_dev` is unverified). Python's standard-library `secrets.token_bytes(32)` uses the OS CSPRNG (256 bits of entropy) with zero extra packages or DB extension dependencies, and avoids returning raw tokens from PostgreSQL to Python. If token generation fails, fail closed (never fall back to `random`).
- **One defined canonical representation (removes ambiguity between generation & lookup):**
  - Raw entropy: `raw_bytes = secrets.token_bytes(32)` (exact 32 bytes).
  - External transport token (cookie / email link): `urlsafe_b64encode(raw_bytes).rstrip(b"=").decode("ascii")` (43 URL-safe ASCII chars; invalid characters or decoded length `!= 32` **must** fail closed in FastAPI *before* calling the DB).
  - Stored & passed digest: **`hashlib.sha256(raw_bytes).digest()` → exact 32-byte `BYTEA`** with `CHECK (octet_length(col) = 32)` on `user_sessions.secret_hash`, `email_verification_challenges.token_hash`, and `password_reset_challenges.token_hash` (no hex/case-normalization ambiguity; half the index/storage size of hex `TEXT`).
  - **Logging rule:** No raw token, cookie header, URL containing a token, or 32-byte SHA-256 digest (raw or hex/base64-encoded) may ever appear in app logs, SQL parameter logs, exception messages, traces, email-sink metadata logs, or JSON response bodies.
- **Exact locations & access matrix (raw token vs. SHA-256 digest):**

| Artifact | Raw Token (`base64url` of 32 bytes) | SHA-256 Digest (`BYTEA`, 32 bytes) |
|---|---|---|
| **Session token** | (1) Auth service memory at issue/rotate; (2) Browser `Secure; HttpOnly; SameSite` cookie (**never** JSON body); (3) FastAPI request memory for current request only. **Never** in DB, logs, traces, or JS. | (1) FastAPI request memory after decoding & hashing cookie; (2) Bound SQL parameter to auth/business DB function; (3) `user_sessions.secret_hash` (`UNIQUE`, `CHECK octet_length = 32`). Accessible only to `mmm_auth_executor`. **Never** returned or logged. |
| **Email verification token** | (1) Auth service memory at issue; (2) Email delivery adapter / local SMTP sink; (3) User mailbox → verification request memory. **Never** in DB, JSON responses, or logs. | (1) Auth service memory after hashing; (2) `email_verification_challenges.token_hash` (`UNIQUE`, `CHECK octet_length = 32`). Accessible only to `mmm_auth_executor`. **Never** returned or logged. |
| **Password reset token** | (1) Auth service memory at issue; (2) Email delivery adapter / local SMTP sink; (3) User mailbox → reset request memory. **Never** in DB, JSON responses, or logs. | (1) Auth service memory after hashing; (2) `password_reset_challenges.token_hash` (`UNIQUE`, `CHECK octet_length = 32`). Accessible only to `mmm_auth_executor`. **Never** returned or logged. |

- **Replay & logging risks:**
  - A **SHA-256 digest is bearer-equivalent** at the DB boundary (anyone stealing a live `secret_hash` from `user_sessions` or SQL logs can present it directly to `validate_session_for_operation` or `resolve_user_session`).
  - Raw tokens can leak via URL access logs, `Referer` headers, proxy logs, email-sink logs, browser extensions, or ORM parameter dumps.
  - Mitigations: single-use consumption (`consumed_at`) under row lock for verification/reset challenges; `revoked_at` + idle/absolute expiry + rotation on login/renewal for sessions; `Referrer-Policy: no-referrer` on token-bearing pages; bind parameters + strict redaction.
- **Expected database function & transaction contracts (owner: `mmm_auth_executor`; caller: `mmm_auth_app` unless noted):**
  - `register_pending_user_with_verification(display_name, email, normalized_email, password_hash, token_digest) → (should_send: BOOLEAN)` → atomically creates `PENDING_EMAIL` account + 24h challenge digest; returns `TRUE` **only** for a brand-new insert (`FALSE` on duplicate); **no `user_id`, email, hash, or token returned**.
  - `lookup_login_credential(normalized_email)` → returns `user_id`, `password_hash`, `account_status`, `email_verified_at`, `credential_version` (auth service runs Argon2id verify; DB cannot prove comparison — see **`UDR-003` Trust-Boundary Analysis** below).
  - `issue_email_verification_challenge(normalized_email, token_digest) → (should_send: BOOLEAN)` → matches exact `normalized_email` + `PENDING_EMAIL`, revokes prior live challenge, enforces DB-fixed 24h expiry (no caller-supplied `expires_at`), enforces resend cooldown/limit, inserts digest, returns **only `should_send: BOOLEAN`** (zero `users` `SELECT` for `mmm_auth_app`, zero enumeration).
  - **Email delivery hand-off (least-privilege, testable):** When `should_send = TRUE`, the auth service delivers the raw 43-char token **in memory only** post-commit to the email address just submitted in that request (via thin email adapter: in-memory fake in tests, local SMTP sink in dev), then discards the reference. **Raw tokens MUST NOT enter PostgreSQL, any outbox table, logs, or JSON responses.** Transient send failures rely on user-initiated resend (`POST /auth/email/resend`). *(Same `should_send: BOOLEAN` contract applies to `issue_password_reset_challenge`.)*
  - `complete_email_verification(token_digest)` → single tx: lock user `FOR UPDATE` → challenge `FOR UPDATE` → re-read → consume once → transition `PENDING_EMAIL → ACTIVE` + set `email_verified_at`; replay fails generically.
  - `create_user_session(verified_user_id, session_digest, expected_credential_version)` → single tx: lock user `FOR SHARE` → verify `ACTIVE`, verified, and matching `credential_version` → apply DB-fixed idle/absolute bounds → insert digest + `credential_version` snapshot. *(**CRITICAL:** DB trusts caller that password check succeeded — see `UDR-003`.)*
  - `resolve_user_session(session_digest)` / `revoke_user_session(session_digest)` / `rotate_user_session(old_digest, new_digest, expected_credential_version)` → single tx, row-locked, check `revoked_at IS NULL`, `idle_expires_at > clock_timestamp()`, `absolute_expires_at > clock_timestamp()`, and matching `credential_version`; never return stored digest.
  - `issue_password_reset_challenge(normalized_email, token_digest)` → DB enforces fixed expiry; generic response.
  - `complete_password_reset(token_digest, new_password_hash)` → single tx: lock user `FOR UPDATE` → challenge `FOR UPDATE` → sessions `FOR UPDATE` (stable order) → consume once → update hash + increment `credential_version` + revoke **all** sessions atomically.
- **Required security proof tests:**
  1. Entropy/format & fail-closed test (rejects malformed base64url / wrong byte length before DB; never uses `random`; `CHECK octet_length = 32` rejects wrong-size digest).
  2. Single-use & concurrency race test: two simultaneous `complete_email_verification` or `complete_password_reset` calls with same digest → exact 1 winner, 1 generic failure.
  3. Password-reset vs session-create race (`credential_version` bump invalidates stale login).
  4. Expired / revoked / rotated / unknown digest fails closed generically (including expiry crossing during lock wait via `clock_timestamp()`).
  5. Log/exception/SQL-echo redaction test asserting zero raw tokens, cookies, or SHA-256 digests appear anywhere in captured logs, responses, or tracebacks.
- **Decision recorded (2026-12-27):** **Approved** (Python `secrets.token_bytes(32)` + 43-char `base64url` transport + 32-byte `BYTEA` SHA-256 digest with `CHECK (octet_length(col) = 32)`, no `pgcrypto` dependency).

#### `UDR-003` — Authentication Trust-Boundary Analysis (`create_user_session`) & Same-Process Dual Credentials — **LOCAL SYNTHETIC-DATA DEV ONLY; PILOT & PROD UNRESOLVED**
*Cross-ref: `PDB-024`, `PDB-025`, `PDB-026`.*

- **CRITICAL — How PostgreSQL knows password verification succeeded: IT DOES NOT.**
  - Under the proposed contract, Argon2id password verification runs **inside Python** after `lookup_login_credential(normalized_email)`. `create_user_session(verified_user_id, session_digest, expected_credential_version)` **cannot independently verify** that a password was presented or matched.
  - PostgreSQL enforces only: (a) the caller holds `mmm_auth_app` credentials, (b) `verified_user_id` is `ACTIVE` and email-verified, (c) `expected_credential_version` matches `users.credential_version`, and (d) session bounds are valid.
  - **Therefore, this trust-boundary issue is NOT solved by the 7-role model.** It is a documented architectural boundary where the auth service is a trusted root.
- **Consequence of a stolen `mmm_auth_app` credential calling `create_user_session` directly:**
  - The attacker can skip password verification entirely: call `lookup_login_credential(email)` → get `user_id` + `credential_version` (and `password_hash` for offline cracking) → call `create_user_session(user_id, attacker_chosen_digest, credential_version)` → immediately hold a valid live session for **any** active, verified account.
  - They can also issue/consume email-verification and password-reset challenges with chosen digests (resetting passwords or verifying accounts without mailbox access), bypass API rate limits, and enumerate accounts.
  - Note: even `lookup_login_credential` alone allows offline cracking of Argon2id hashes, though strong passwords + Argon2id slow that down; direct `create_user_session` requires **no password cracking at all**.
- **Risk comparison (three distinct threat actors — do not conflate):**

| Threat | Can mint arbitrary user session? | Can read `password_hash`? | Can impersonate user on business ops? | Mitigated by 7-role split alone? |
|---|---|---|---|---|
| **Stolen `mmm_app` credential only** | **No** (no EXECUTE on auth functions) | **No** | **No** (requires live stolen user cookie/digest) | **Yes** |
| **Stolen `mmm_auth_app` credential only** | **Yes** (direct call to `create_user_session`) | **Yes** (via `lookup_login_credential`) | **Yes** (mint session digest, then need `mmm_app` or web API to use it) | **No — HIGH residual risk** |
| **Compromised FastAPI process (same-process pools)** | **Yes** (holds both DB creds) | **Yes** | **Yes** (holds both DB creds + live user cookies) | **No — zero process isolation** |

- **Mitigation evaluation — strictly separating Prevention, Detection, and Recovery:**

| Mitigation | Layer | Stops arbitrary `create_user_session` when `mmm_auth_app` **itself** is stolen? | Trade-offs / Feasibility (no paid infra, no unnecessary microservices) |
|---|---|---|---|
| **Separate authentication OS process with OS-level credential isolation** | **Prevention** *(against business-API compromise ONLY)* | **No** (if `mmm_auth_app` is stolen from the auth process, attacker still calls `create_user_session`). **Yes** against a compromise confined to the business API process. | Adds 2nd runtime/deployable, internal RPC + service auth, tracing, and Windows dev overhead. Feasible at ₹0 locally, may raise hosting cost in prod. Does **not** stop live cookie replay observed by the business API. |
| **Restricted auth function contracts & DB-side rate limits** | **Partial Prevention / Throttling** | **No** (direct SQL can still mint at least 1 session for a targeted active user). | Fixed DB expiry bounds, removing caller `expires_at`, restricting output columns (never return `secret_hash`), and per-account/IP DB throttling slow mass enumeration/minting — they do **not** prevent a single targeted arbitrary session creation. |
| **Network & database privilege restrictions** | **Prevention** *(reduces attack surface)* | **No** (once an attacker reaches DB *and* holds `mmm_auth_app`, DB grants allow calling `create_user_session`). | Loopback-only (`127.0.0.1`) in dev, private subnet/firewall + TLS + `pg_hba.conf` client restrictions + no `PUBLIC` `CONNECT`/no DDL/no business DML limit *who* can use a stolen credential remotely. Low cost, strongly recommended in all environments. |
| **Feasible mechanism to prevent arbitrary session creation *with* a compromised `mmm_auth_app`?** | **Prevention** | **None exists inside PostgreSQL alone under Argon2id app-side verification.** | Core PG/`pgcrypto` cannot verify Argon2id (downgrading to `crypt()` weakens password hashing); core PG has no asymmetric JWS/Ed25519 verifier (`PDD v0.7`); and any signing key held by the compromised auth caller is stolen too. True prevention requires either a separate hardware/protocol factor verified directly by the trust root (e.g., external IdP or WebAuthn verifier) — outside current MVP stack. |
| **Distinct `application_name`, auth audit logs & anomaly alerts** | **Detection ONLY** *(does NOT prevent attack)* | **No** | Logging `auth_session_created` (no raw token/digest), client IP/app name, and alerting on login spikes or session-creation-without-lookup detects abuse *after* it occurs. |
| **Rapid revocation, `credential_version` bump & credential rotation** | **Recovery ONLY** *(does NOT prevent attack)* | **No** | Rotating `mmm_auth_app`, bumping `credential_version`, and revoking all sessions limits blast radius after compromise is detected. |

- **Explicit environment-by-environment status:**

| Environment | Status | Basis |
|---|---|---|
| **Local development (synthetic data ONLY)** | **APPROVED (2026-12-27)** | Loopback-only PG 18.7 port `5434`, synthetic users only, ignored local `.env`, no real emails/passwords. |
| **Controlled pilot (real people's personal data — `M5b`)** | **UNRESOLVED — NOT approved** | Separate OS-process isolation protects against a compromise confined to the **business API process**, **NOT** against arbitrary session creation if `mmm_auth_app` credentials are stolen. Network restrictions and monitoring do **not** solve that threat either. Before admitting any real personal data, `M5b` requires **either** a stronger trust mechanism **or** explicit formal acceptance of the `mmm_auth_app` residual risk (plus full `M5b` baseline controls). |
| **Public / commercial production (Phase 11)** | **UNRESOLVED — NOT approved** | Same threat boundary applies: separate OS-process isolation, network restrictions, and monitoring do **not** prevent arbitrary session creation if `mmm_auth_app` is compromised. Requires **either** a stronger trust mechanism (e.g., separate verifier/IdP outside `mmm_auth_app`) **or** explicit formal residual-risk acceptance + private DB network, TLS, secret manager, detection alerting, and recovery runbook. |

- **Remaining user decision:** Decide the authentication-boundary posture for **`M5b` (controlled real-data pilot)** and **Phase 11 (public production)**. *(No decision needed to start local synthetic-data development.)*

#### `UDR-004` — Session-digest actor derivation & protected `operation_contexts` — **DIRECTION APPROVED (proof tests mandatory)**
*Cross-ref: `PDB-019`, `PDB-023`.*

- **Why:** Caller-supplied `actor_user_id` parameters and `SET LOCAL app.actor_user_id` GUCs are forgeable by any holder of `mmm_app` credentials and do not prove authentication.
- **Where raw token vs. digest exist & component access:**
  - **Browser:** holds raw session cookie (`HttpOnly`, `Secure`, `SameSite`). Never sees digest.
  - **FastAPI business endpoint:** decodes raw cookie in memory → checks exact 32-byte length → computes `sha256(raw_bytes).digest()` (`BYTEA`, 32 B) → passes **only `session_digest`** to the named business function.
  - **Business SQL function (`mmm_operation_executor`, called by `mmm_app`):** receives `session_digest` and typed target args — **never** `actor_user_id` or custom GUCs. Calls private `validate_session_for_operation(session_digest)` (`mmm_auth_executor` owner; `EXECUTE` **only** to `mmm_operation_executor`).
  - **Private validator (`mmm_auth_executor`):** locks `users` (`FOR SHARE`) → `user_sessions` (`FOR UPDATE` when refreshing idle else `FOR SHARE`), re-reads after wait, verifies: `account_status = 'ACTIVE'`, `email_verified_at IS NOT NULL`, `revoked_at IS NULL`, `idle_expires_at > clock_timestamp()`, `absolute_expires_at > clock_timestamp()`, `idle_expires_at <= absolute_expires_at`, and `user_sessions.credential_version = users.credential_version`. Optionally updates `last_seen_at` / `idle_expires_at` (capped at `absolute_expires_at`). Returns `(derived_user_id, eligible_account_facts)` — **never** returns `secret_hash`.
  - **`operation_contexts` table (owned by `mmm_schema_owner`; `SELECT`/`INSERT`/table-level `DELETE` only by `mmm_operation_executor`):** stores `(transaction_id, backend_pid, context_id, actor_user_id, operation_code, workspace_id, target_type, target_id, request_fingerprint)`. **No access** for `mmm_app`, `mmm_auth_app`, or `PUBLIC`.
  - **History/validation triggers (`mmm_history_writer`):** call private `read_current_operation_context()` (`EXECUTE` only to `mmm_history_writer`) during DML; verify `(pg_current_xact_id(), pg_backend_pid())`, `actor_user_id`, `operation_code`, `workspace_id`, `target_type`/`target_id`, and permitted event transition against `OLD`/`NEW` rows; insert append-only history row. Missing, duplicate, or mismatched context **aborts the transaction**.
- **Replay & logging risks:**
  - A separately stolen valid session cookie/digest can replay any permitted action of that user until expiry/revocation (mitigated by idle TTL, logout/reset revocation, CSRF, `HttpOnly`/`Secure`, log redaction).
  - Never log raw token, cookie, or SHA-256 digest in FastAPI, SQLAlchemy, PostgreSQL `log_statement`, exception traces, or test output.
- **Mandatory single-connection transaction contract (fixed ordering vs `v0.8`):**
  1. One checked-out SQLAlchemy `Session` connection, explicit `BEGIN` (no autocommit, no connection switch, no nested top-level business calls).
  2. Call named business function with `session_digest` (`BYTEA`, 32 B) + typed target args.
  3. Inside function: `validate_session_for_operation(session_digest)` locks, re-reads after wait, validates status/revocation/expiry/`credential_version`, and derives `actor_user_id`.
  4. Authorize `actor_user_id` against membership/owner/workspace/wedding/target; lock parents in stable order (users asc → session → workspace → wedding → membership/family) and re-read after wait.
  5. `open_operation_context(...)` inserts **one** context row for `(pg_current_xact_id(), pg_backend_pid())` **before** business DML.
  6. Execute business DML → row triggers invoke `read_current_operation_context()` and write append-only history.
  7. `close_operation_context(context_id)` deletes that row (table-level `DELETE`). Deferred constraint trigger fails `COMMIT` if any context row remains open.
  8. `COMMIT` only on success; any exception or deferred failure rolls back idle update, context, business rows, and history atomically.
- **Required negative & security proof tests:**
  1. **Forged actor identity:** business function rejects any spoofed `SET LOCAL app.actor_user_id = '<victim>'`; no `actor_user_id` param exists; `mmm_app` gets permission denied on `operation_contexts`, history tables, and `validate_session_for_operation`.
  2. **Replay:** consumed verification/reset digest, revoked session digest, rotated-out `old_digest`, and expired digest (including crossing expiry during a lock wait) all fail closed with zero state change.
  3. **Concurrent logout / password reset vs business call:** Session A holds business user/session lock or Session B commits logout/reset first → deterministic `READ COMMITTED` serialization; if logout/reset commits first, waiting business call re-reads and fails closed.
  4. **Missing / leaked context:** privileged test triggering DML without context aborts; leaked open context fails deferred commit check.
  5. **Rollback atomicity:** injected exception after DML & trigger insert rolls back `last_seen_at`/`idle_expires_at`, `operation_contexts`, business row, and history row together.
  6. **Log redaction:** captured app logs, SQL logs, exceptions, and HTTP responses contain zero raw tokens, cookies, or SHA-256 digests.
- **Decision recorded (2026-12-27):** **Architecture direction approved; proof tests mandatory** (all 6 negative/security tests above + `TPO-03`/`TPO-05` must pass on disposable PG 18.7).

### B.2 Detailed Account Lifecycle (`UDR-005`) — **APPROVED**

*Five states approved from `PDD v0.3 §4.1` (`p. 5`) and `PDD v0.9 §7`: **`PENDING_EMAIL`**, **`ACTIVE`**, **`SUSPENDED`**, **`LOCKED`**, **`DEACTIVATED`**. Unapproved administrative workflows remain **deferred** (`DFR-06`, `DFR-07`).*

| State | Login eligible? | Existing sessions valid? | Session invalidation on entry | Allowed outgoing transitions | Initiator (no unapproved admin workflow invented) | Reactivation permitted? |
|---|---|---|---|---|---|---|
| **`PENDING_EMAIL`** | **No** *(password reset does NOT verify)* | **None** *(cannot create sessions)* | N/A (no sessions allowed) | `→ ACTIVE`<br>*(Direct `→ DEACTIVATED` blocked by strict `email_verified_at IS NOT NULL` CHECK — unverified cleanup must delete/purge under deferred `DFR-06` or revisit CHECK)* | Verification: single-use emailed token via `complete_email_verification` (sets `email_verified_at = clock_timestamp()`). | N/A (becomes `ACTIVE` on verification) |
| **`ACTIVE`** | **Yes** | **Yes** *(while unrevoked, unexpired, & `credential_version` matches)* | N/A | `→ SUSPENDED`<br>`→ LOCKED`<br>`→ DEACTIVATED` | `SUSPENDED` / `DEACTIVATED` / `LOCKED` triggers: **not yet approved — deferred (`DFR-06`, `DFR-07`)**. | N/A |
| **`SUSPENDED`** | **No** | **No** | **Mandatory:** revoke **all** open sessions (`revoked_at = clock_timestamp()`) & increment `users.credential_version` atomically | `→ ACTIVE` *(deferred)*<br>`→ DEACTIVATED` *(deferred)* | **No admin workflow approved yet (`DFR-07`).** Password reset & email verification **cannot** reactivate. | **Deferred (`DFR-07`).** *If ever reactivated, **previously revoked sessions MUST remain revoked** — fresh login required.* |
| **`LOCKED`** | **No** | **No** | **Mandatory:** revoke **all** open sessions & increment `users.credential_version` atomically *(or block all + revoke — to finalize before Phase 3 lock feature)* | `→ ACTIVE` *(deferred)*<br>`→ SUSPENDED` *(deferred)*<br>`→ DEACTIVATED` *(deferred)* | Lock threshold/duration & unlock workflow: **unapproved — deferred (`DFR-07`)**. Password reset does **not** silently unlock unless approved. | **Deferred (`DFR-07`).** *If ever unlocked/reactivated, **previously revoked sessions MUST remain revoked** — fresh login required.* |
| **`DEACTIVATED`** | **No** | **No** | **Mandatory:** revoke **all** open sessions & increment `users.credential_version` atomically | **Terminal** *(anonymisation/erasure handled separately per `DBADR-014`)* | Self-deletion / privacy workflow: **deferred (`DFR-06`)**. | **No (terminal).** Previously revoked sessions can never be restored. |

- **Non-negotiable reactivation invariant (approved under `UDR-005`):**
  - Any transition `ACTIVE → SUSPENDED | LOCKED | DEACTIVATED` atomically sets `revoked_at = clock_timestamp()` on every open `user_sessions` row **and** increments `users.credential_version`.
  - **Reactivation (`SUSPENDED | LOCKED → ACTIVE`) NEVER clears `revoked_at`, NEVER re-enables old cookies/digests, and NEVER decrements `credential_version`.** A reactivated user must complete a brand-new authentication flow creating a new `user_sessions` row stamped with the current `credential_version`.
- **Decision recorded (2026-12-27): `UDR-005` APPROVED** — all 5 states (`PENDING_EMAIL`, `ACTIVE`, `SUSPENDED`, `LOCKED`, `DEACTIVATED`), atomic session invalidation + `users.credential_version` increment on exit from `ACTIVE`, non-negotiable reactivation invariant (reactivation **never** restores revoked sessions — fresh login required), generic HTTP `202` email-verification resend contract (exact match check, no `users` `SELECT` by `mmm_auth_app`), and password-reset restrictions (revokes all sessions, bumps `credential_version`, never verifies `PENDING_EMAIL` or reactivates `SUSPENDED`/`LOCKED`/`DEACTIVATED`). Unapproved admin workflows (`LOCKED` thresholds, `SUSPENDED` admin endpoints, `DEACTIVATED` erasure/self-deletion) remain **deferred** (`DFR-06`, `DFR-07`).

---

### B.3 Approved Permission Matrix & Phase 3–4 Mapping (`UDR-012`) — **APPROVED (13/13 Sub-Decisions)**

*All 13 explicit sub-decisions were provided and applied 2026-12-27. Full authoritative spec: `docs/architecture/Permission-Catalogue-v1.1.md`.*

#### 1. Approved 10-Role Matrix Summary (Restores `FAMILY_FINANCIAL_APPROVER`)
Legend: `G` = Granted within scope · `A` = Scoped assignment only · `C` = Conditional · `—` = Denied / not granted by default.

| Group | `OWNER` | `COUPLE_ADMIN` | `FAM_ORG` | `FIN_APPROVER` | `PLANNER` | `PLAN_TEAM` | `FAM_VIEWER` | `EVENT_LEAD` | `CHECKIN` | `GUEST` |
|---|---|---|---|---|---|---|---|---|---|---|
| **Workspace administration** | `G` | `—` *(excluded from update & member ops)* | `—` | `—` | `—` | `—` | `—` | `—` | `—` | `—` |
| **Family management** | `C` | `C` *(assigned families only)* | `G` *(own family scope — **does NOT grant `family.member.add`, direct termination, or unlisted permissions**)* | `—` | `—` | `—` | `—` | `—` | `—` | `—` |
| **Shared guest records** | `G` | `G` | `C` | `—` | `A` | `A` | `C` | `A` | `A` (min) | `—` |
| **Family-private guest records** | `C` | `—` *(summary only)* | `G` | `—` | `—` | `—` | **`—` (Denied)** | `—` | `—` | `—` |
| **Shared finance** | `C` | `G` | `C` | **`—` (Denied unless separately approved)** | `C` | `—` | `—` | `—` | `—` | `—` |
| **Private family finance** | `—` | `—` | `—` | **`A` (assigned only)** | `—` | `—` | `—` | `—` | `—` | `—` |
| **Financial approval** | `A` | `A` | `—` | **`A` (assigned only)** | `—` | `—` | `—` | `—` | `—` | `—` |
| **Announcements** | `G` | `G` | `C` | `—` | `C` | `—` | **`C` (shared/published view only)** | `C` (req) | `—` | **`C` (published intended for them only)** |
| **Incidents** | `G` | `G` | `C` | `—` | `A` | `A` | **`—` (cannot browse)** | `A` | `C` (report) | **`C` (submit restricted report only; cannot browse)** |
| **Access administration** | `G` | `C` *(scoped audit read)* | **`—`** *(audit access restricted to `OWNER` & scoped `COUPLE_ADMIN`; do not expand)* | `—` | `—` | `—` | `—` | `—` | `—` | `—` |

#### 2. Naming Rule & Duplicate Removal
- **Canonical rule:** 3-segment `module.resource.action` (`PC v1.0 §3`). Legacy 2-segment codes (e.g., `PC v1.0 §5.1` `workspace.view` → canonical `workspace.record.view`; `PC v1.0 §5.2` `family.view` → canonical `family.record.view`) are replaced; the **database and permission evaluator must use ONLY canonical three-segment codes**.
- **Duplicate removed (`UDR-012 #12`):** Keep **`report.finance.export`**; remove **`finance.report.export`**.

#### 3. Approved Policy for `workspace.record.create`, `wedding.record.create`, and `family.create`
| Code | Approved Policy | Status |
|---|---|---|
| **`workspace.record.create`** *(doc-only alias: `workspace.create`)* | Verified, authenticated `ACTIVE` user only (`CFM-12`). DB & evaluator use `workspace.record.create` only. | **Approved** (`UDR-012 #5`) |
| **`wedding.record.create`** *(doc-only alias: `wedding.create`)* | `WORKSPACE_OWNER` only (active workspace required). DB & evaluator use `wedding.record.create` only. | **Approved** (`UDR-012 #6`) |
| **`family.create`** | **No public `family.create` endpoint.** `BRIDE` and `GROOM` families created atomically only through `create_wedding_with_families` (`CFM-10`). | **Approved** (`UDR-012 #9`) |

#### 4. Approved Phase 3–4 Endpoint-to-Permission Summary
- Full endpoint-by-endpoint matrix & `401`/`403`/`404`/`409` denial rules are maintained in `docs/architecture/Permission-Catalogue-v1.1.md §6`.
- Key approved policies applied: `GET /auth/sessions`, `DELETE /auth/sessions/{id}`, `POST /auth/logout-all` included in Phase 3 (own sessions only, `#10`); `COUPLE_ADMIN` excluded from workspace update & workspace-member suspend/restore/end (`#11`); scoped `COUPLE_ADMIN` may **add** members only for explicitly assigned families and eligible same-workspace targets (`#7`); wedding audit read granted to `WORKSPACE_OWNER` and explicitly scoped `COUPLE_ADMIN` with server-side redaction (`#8`).
- **Explicit family-membership termination (`POST /weddings/{wd}/family-memberships/{fmid}/end`):** **Deferred pending explicit permission decision** (`UDR-012 #7` approved *adding* members only — do not silently extend to direct termination).
- **Non-owner workspace-membership end effect on linked family memberships (`DFR-15` Option C — APPROVED 2026-12-28):** Linked `family_memberships` rows remain `ACTIVE` unchanged (no automatic `ENDED` transition, no `WORKSPACE_MEMBERSHIP_ENDED` event); effective access is disabled because `wm.status <> 'ACTIVE'`. Rejoining creates a new `workspace_membership_id` and new `family_memberships` row (`UNIQUE (family_id, workspace_membership_id) WHERE status = 'ACTIVE'`).
- *Ownership transfer (`POST /workspaces/{id}/ownership-transfer`) omitted (`CFM-08`). Family deactivation omitted (`DFR-03`).*

---

### B.4 Approved Scope Decisions (`UDR-006`, `UDR-008a`, `UDR-008b`)

| ID | Cross-Ref | Decision | Recorded Status (2026-12-27) | Consequences / Impact |
|---|---|---|---|---|
| `UDR-006` | `API v1.0 §§4.4–4.5`, `PDD v0.9 §7` | **Web cookie-only MVP** (defer `user_refresh_tokens`, `device_name`, and mobile bearer flow to Phase 12; defer `/auth/phone/verify`). | **APPROVED** | Avoids unused mobile refresh tables during solo web MVP; `/auth/sessions`, `DELETE /auth/sessions/{id}`, and `/auth/logout-all` approved under `UDR-012 #10`. |
| `UDR-008a` | `DBADR-001` | **Inactive-workspace owner behavior:** allow `current_owner_membership_id = NULL` only when workspace is inactive (history retained); require valid `ACTIVE` owner membership on reactivation in same transaction. | **APPROVED** | Unblocks `workspaces` status/trigger constraints (direction already in `CFM-06`). |
| `UDR-008b` | `DBADR-004` | **Wedding archive & reactivation rules:** archiving preserves family rows/statuses/memberships/history unchanged; reactivation enforces exact 1 active `BRIDE` + 1 active `GROOM` in same transaction. | **APPROVED** | Unblocks `weddings`/`families` deferred trigger logic. |

---

## C. Technical Proof Obligations & Recommended Engineering Defaults

These are **engineering implementation and verification duties**, not open user-approval items (documented with their recommended defaults so you can override any default if desired):

| ID | Technical Obligation / Default | Recommended Engineering Default | Proof Required (Phase 2 / 3) |
|---|---|---|---|
| `TPO-01` | **PG 18.7 temporary privilege handoff & grants** (`PDB-007`, `PDB-009`, `DBADR-009/010`) | Bootstrap admin (manual, outside app/CI/Git, external operator log) grants temporary `SET TRUE, INHERIT FALSE, ADMIN FALSE` edges and temporary schema `CREATE` directly to target function owners; **table-level `DELETE`** on `operation_contexts`; revoke `PUBLIC` `CONNECT`/`TEMPORARY`/`CREATE`/`EXECUTE`; `ALTER DEFAULT PRIVILEGES` under `mmm_schema_owner`; crash-cleanup checklist. | Disposable PG 18.7 run: verify catalog owners, `SECURITY DEFINER`, fixed `search_path`, ACLs, and full revocation of temp grants. *(Note: confirm local bootstrap admin custody stays manual before Phase 2 execution.)* |
| `TPO-02` | **Disposable PG 18.7 test DB & retry policy** (`PDB-010`, `DBADR-012`) | Uniquely named DB (`make_my_marriage_test_<run_id>`) + test-only roles created/dropped by test admin — **never** `make_my_marriage_dev`. Retry whole idempotent transactions on `40P01` / `40001` only, max **3 attempts** with bounded jitter. | Automated fixture self-check verifies run tag & DB name before `DROP`. |
| `TPO-03` | **Two-session `READ COMMITTED` concurrency proof** | Lock order: users asc → session → workspace → wedding → membership/family; post-wait re-read as separate statement; `clock_timestamp()` expiry checks. | Two-session tests: owner vs suspend/end, competing `BRIDE`/`GROOM` insert/status update via test-only privileged path (`DFR-03` deferred), reset vs session create, duplicate token consume, expiry after lock wait, operation-context leak, `DFR-15` (`ENDED`) access vs end, `DFR-16` (`SUSPENDED`) access vs suspend/restore. |
| `TPO-04` | **Fix `PDD v0.9` internal defects in `PDD v1.0`** | Fix `DELETE` column-level typo → table-level; reconcile `user_sessions.credential_version`; remove caller-supplied `expires_at` / enforce DB-fixed bounds; unify `request_fingerprint`; deduplicate `§§8` & `10`; fix idle-refresh lock wording (`always FOR UPDATE` vs conditional); restore full `PDB-001`–`PDB-029` ledger. | Review diff of `PDD v1.0` before writing Alembic revision `001`. |
| `TPO-05` | **Log, exception & SQL redaction** | Structured log filter + parameterized queries + disabled SQL echo of secrets + `Referrer-Policy: no-referrer` on token URLs. | Automated test asserts zero passwords, raw tokens, cookies, or SHA-256 digests in app logs, HTTP responses, and captured exceptions. |
| `TPO-06` | **Baseline auth/session engineering defaults** | Argon2id password hashing; `12h` idle / `7d` absolute web session TTL (configurable); `Secure` (prod/HTTPS), `HttpOnly`, `SameSite=Lax` cookie + CSRF token header on state-changing requests; `24h` email-verification & `30m` password-reset TTLs (proposed). | Unit + API security tests (cookie flags, CSRF rejection, expiry). |

---

## D. Decisions That Can Safely Wait Until Later Phases

These do **not** block Phase 0 closure or Phase 2 foundation DDL:

| ID | Topic | Target Phase | Notes / Recommended Placeholder |
|---|---|---|---|
| `DFR-01` | Ownership-transfer acceptance workflow & admin recovery (`CFM-08`, `DBADR-002`) | Phase 12 (or post-pilot) | Explicitly deferred; no endpoint/function until approved |
| `DFR-02` | Concrete **local dev SMTP capture tool** (`DBADR-011`) | Phase 3 | In-memory fake for automated tests; lightweight native Windows sink (e.g., Python `aiosmtpd` script or standalone Mailpit binary — ₹0, no Docker) for manual dev |
| `DFR-03` | **Family deactivation** dependent-record dispositions (`PDB-006`, `DBADR-005`) | Post-pilot / when needed | Defer deactivation (no endpoint/grant in initial release) so private records/expenses are never orphaned or exposed |
| `DFR-04` | History read grants & external immutable audit sink (`PDB-008`) | Phase 4 / 11 | Minimum read-only redacted audit endpoint for Workspace Owner/Couple Admin in Phase 4; external sink decision before high-assurance prod |
| `DFR-05` | PostgreSQL Row-Level Security (RLS) defence in depth | Phase 11 / 12 | Application + composite-FK enforcement primary for MVP |
| `DFR-06` | Legal retention periods, anonymisation thresholds, hard-delete exceptions & India DPDP review (`DBADR-014`) | Phase 11 (before public prod) | No invented durations; restrict/archive until legal review |
| `DFR-07` | MFA policy for privileged users & suspended-account reactivation | Phase 11 | Not exposed in initial auth API |
| `DFR-08` | Guest link TTL (30d), OTP defaults (5m / 5 tries / 60s / 3/hr), guest contact encryption key mgmt, household RSVP edge cases, CSV multi-step API | Phase 6 | Resolve right before Phase 6 DDL |
| `DFR-09` | Finance high-value approval thresholds, refund rules, split-expense heuristics | Phase 7 | Configurable per wedding; no hard-coded business amount |
| `DFR-10` | Media quotas (10 GB/wedding, 20 MB/img), CDN, guest-upload moderation, malware scanning | Phase 8 | Local filesystem only in dev; no S3 SDK until prod chosen |
| `DFR-11` | Email / official WhatsApp Business / SMS / Livestream / Maps / AI external providers & budgets | Phase 9 / 11 / 12 | Mocked/local in dev; ₹0 target |
| `DFR-12` | Incident response escalation timers, walk-in policy, offline guest-list disposal | Phase 10 | Resolve before Phase 10 |
| `DFR-13` | Production hosting, RPO/RTO (proposed 24h / 8h), SLOs, pricing, domain/trademark | Phase 11 | Commercial-use terms verified before choosing host |
| `DFR-14` | `pgcrypto` (only if `UDR-002` rejects Python `secrets`) or future JWS/Ed25519 verifier (`PDB-020`) | Only if reconsidered | Not needed under recommended path |
| `DFR-15` | **Non-owner workspace membership `ENDED` effect on linked `ACTIVE` family memberships** | **APPROVED — Option C (2026-12-28)** | Applies **STRICTLY to `ENDED`** workspace memberships: linked `family_memberships` rows remain `ACTIVE` unchanged; effective access disabled because `wm.status <> 'ACTIVE'`. **No** automatic `ENDED` transition, **no** `WORKSPACE_MEMBERSHIP_ENDED` event. Replacement partial unique index: `UNIQUE (family_id, workspace_membership_id) WHERE status = 'ACTIVE'`. Direct family-membership termination remains deferred. **Does NOT cover `SUSPENDED` (see `DFR-16`).** |
| `DFR-16` | **Non-owner workspace membership `SUSPENDED` effect on linked `ACTIVE` family memberships** | **APPROVED (2026-12-28)** | Separate from `DFR-15` (`ENDED` only). On `SUSPENDED`: linked `family_memberships` remain `ACTIVE` unchanged; effective access denied while `wm.status <> 'ACTIVE'`; **no** row modification, **no** termination event. Restoring `wm` (`SUSPENDED → ACTIVE`) restores effective access eligibility with **no** new family membership automatically created. |

---

## E. Documentation & Repository Hygiene Actions (Separate From DB Approvals)

These items do **not** block database architecture decisions and can be handled independently:

| ID | Action | Priority | Notes |
|---|---|---|---|
| `HYG-01` | Decide Git tracking & sanitisation for `docs/` (formerly `UDR-015`): 8 untracked PDFs contain populated Author/XMP metadata and undecoded `application/c2pa` manifests | Before pushing `docs/` to GitHub | Keep unsanitised PDFs local or `.gitignore`d; decide separately whether to run `Publication Copy Sanitisation Proposal - Draft.md` or commit approved markdown docs only |
| `HYG-02` | Update `README.md` to mention PostgreSQL 14 **and** 19, approved DB role set, and deduplicate `.env` precedence note (`lines 32–34`) | Phase 0 | Minor doc accuracy cleanup |
| `HYG-03` | Fix stale/broken citations in markdown drafts: `DBADR v1.1` reference to non-existent `PDD v0.3 §27`, ambiguous `"HLD v1.3"` vs `SDD v1.3` citations, and note stale `API v1.0 §22 → PDD v0.3` | Phase 0 (when producing `PDD v1.0` / `DBADR v1.2`) | Avoids future reader confusion |
| `HYG-04` | Align `API-Foundation-Contract-v1.1.md` to omit `POST /workspaces/{id}/ownership-transfer` per confirmed deferral `CFM-08` | **Completed (2026-12-27)** | Verified omitted in `docs/api/API-Foundation-Contract-v1.1.md §4.1` |
| `HYG-05` | Repair local ACL on `services/api/.pytest_cache/` (removes non-failing `PytestCacheWarning`) | Whenever convenient | Windows local directory permission only |
| `HYG-06` | Keep missing historical docs (`Repository Foundation Plan v2.2`, `Corrected P0 Database Design v2.0`) recorded as unrecovered/closed | Closed | Do not attempt to reconstruct |

---

## Quick Approval Checklist — Final Phase 0 Status

**Approved / confirmed (all Phase 0 & pre-DDL decisions closed):** `CFM-01`–`CFM-14`, `UDR-001` (with proof obligations), `UDR-002`, `UDR-003` (**local synthetic-data dev ONLY**), `UDR-004` (architecture direction; proof tests mandatory), `UDR-005` (**approved**, admin workflows deferred), `UDR-006` (web cookie-only MVP), `UDR-008a`, `UDR-008b`, **`UDR-012` (all 13 sub-decisions approved 2026-12-27)**, **`DFR-15` Option C (`ENDED`, approved 2026-12-28)**, **`DFR-16` (`SUSPENDED`, approved 2026-12-28)**.

**Remaining open items (zero pre-DDL blockers remain — only Phase 2 execution authorization + later-phase items):**
1. **`UDR-003` for real-data pilot (`M5b`) & public production (Phase 11):** Explicitly **UNRESOLVED** (separate OS process protects only against business-API compromise, *not* stolen `mmm_auth_app`; network restrictions & monitoring do *not* solve that threat; requires a stronger trust mechanism or explicit formal residual-risk acceptance before any real personal data enters the system).
2. **Direct family-membership termination (`POST /weddings/{wd}/family-memberships/{fmid}/end`):** Deferred pending explicit permission decision (`UDR-012 #7` approved adding members only; `end_family_membership` removed from `mmm_app` `EXECUTE` in `Physical-Database-Design-v1.0.md §5.2`).
3. **Unverified `PENDING_EMAIL` cleanup policy (`DFR-06`):** Because strict `users.email_verified_at` CHECK forbids `PENDING_EMAIL → DEACTIVATED` with `NULL`, decide delete/purge workflow in Phase 11 privacy spec.
4. **Explicit Phase 2 execution authorization:** Required before connecting to PostgreSQL `18.7`, bootstrapping roles/DB on port `5434`, writing application code, or creating/running Alembic migrations.

**Ready specifications drafted (zero DB/code changes made):**
- `docs/architecture/Physical-Database-Design-v1.0.md`
- `docs/database/Database-Bootstrap-and-Migration-Specification-v1.0.md`
- `docs/architecture/Permission-Catalogue-v1.1.md`
- `docs/api/API-Foundation-Contract-v1.1.md`
