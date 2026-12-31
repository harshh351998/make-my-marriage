# API Foundation Contract v1.1 — Phase 3–4 Web MVP

**Prepared:** 2026-12-27  
**Supersedes:** Aligns and narrows `Make My Marriage API Design.pdf` v1.0 for the Phase 3–4 foundation slice.  
**Status:** Specification draft ready for review (**no routes or code modified yet**).  
**Scope:** `/api/v1` conventions, web cookie-only authentication (`UDR-006`), workspaces, memberships, weddings, atomic `BRIDE`/`GROOM` families, family memberships, and redacted audit reads.  
**Deferred:** Mobile `access_token`/`refresh_token` (`user_refresh_tokens`) deferred to **Phase 12** (`UDR-006`); ownership transfer (`POST /workspaces/{id}/ownership-transfer`) omitted per confirmed deferral **`CFM-08`**; family deactivation omitted (`DFR-03`).

---

## 1. Versioning, Envelopes & Conventions

- **Base URL:** `/api/v1` (local dev: `http://127.0.0.1:8000/api/v1`, proxied same-origin via Next.js `apps/web` server using `API_INTERNAL_BASE_URL`).
- **Success envelope (single resource):**
  ```json
  { "success": true, "data": { ... }, "meta": { "request_id": "uuid" } }
  ```
- **Success envelope (collection):**
  ```json
  { "success": true, "data": [ ... ], "meta": { "page": 1, "page_size": 20, "total_items": 0, "total_pages": 0, "request_id": "uuid" } }
  ```
- **Error envelope:**
  ```json
  { "success": false, "error": { "code": "ERROR_CODE", "message": "Human-readable safe message", "details": [] }, "meta": { "request_id": "uuid" } }
  ```
- **Key headers:** `X-Request-ID` (propagated/generated), `X-CSRF-Token` (required on cookie-authenticated `POST`/`PATCH`/`DELETE`), `Idempotency-Key` (where noted), `If-Match` / `ETag` (optimistic concurrency where applicable).
- **Identifiers:** UUIDs only. All timestamps returned in ISO 8601 UTC (`Z`).
- **No secrets in JSON or logs:** Never return `password_hash`, `secret_hash`, `token_hash`, raw session cookies, verification tokens, or reset tokens in any JSON body, error detail, log, or trace.

---

## 2. Cookie Security & CSRF Protection (`UDR-002`, `UDR-006`)

- **Session cookie:**
  - Value: 43-char URL-safe `base64url` encoding of `secrets.token_bytes(32)` (no padding). FastAPI validates length & decodes to 32 bytes, computes `hashlib.sha256(raw_bytes).digest()` (`BYTEA`, 32 B), and passes **only** the digest to PostgreSQL.
  - Attributes: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` (`true` on HTTPS / pilot / prod; configurable for `http://localhost` local dev only).
  - Lifetime: DB-enforced **12h idle / 7d absolute** (`clock_timestamp()`). Client cannot request arbitrary expiry.
- **CSRF protection:**
  - Required on every state-changing cookie-authenticated endpoint (`POST`, `PATCH`, `DELETE`).
  - Verify `Origin` / `Referer` matches configured `MMM_WEB_ORIGIN` + double-submit or server-bound CSRF token header (`X-CSRF-Token`). Missing/invalid CSRF → **`403 CSRF_VALIDATION_FAILED`**.
- **Referrer safety:** Token-bearing pages (email verification / password reset) send `Referrer-Policy: no-referrer`.

---

## 3. Authentication Endpoints (Web Cookie-Only MVP — `mmm_auth_app` Pool)

> **Trust-boundary reminder (`UDR-003`):** Same-process FastAPI dual credentials (`mmm_app` + `mmm_auth_app`) are approved for **local synthetic-data development ONLY**. Audit logs/alerts **do not prevent** a stolen `mmm_auth_app` credential from calling `create_user_session` directly. Real-data pilot (`M5b`) and public production remain **UNRESOLVED**.

| Method & Endpoint | Request Body | Success Response | Key Security & Error Rules |
|---|---|---|---|
| `POST /auth/register` | `{ display_name, email, password }` | `202` generic accepted (no enumeration) | Creates `PENDING_EMAIL` only; Argon2id hash; generates verification token w/ Python `secrets` + 32-B SHA-256 `BYTEA` digest (24h DB-fixed TTL). Calls `register_pending_user_with_verification(...) → (should_send: BOOLEAN)`; sends raw token **in memory only** post-commit via thin email adapter **only if `should_send = TRUE`**, then discards it. Zero `users` `SELECT` for `mmm_auth_app`; **raw tokens never enter DB, outbox tables, logs, or JSON**. Rate-limited (`429`). |
| `POST /auth/email/verify` | `{ token }` | `200 { account_status: "ACTIVE", email_verified: true }` | Decodes 43-char token → SHA-256 `BYTEA`. Single-use lock (`user → challenge`), transitions `PENDING_EMAIL → ACTIVE`. Expired/replayed/invalid → generic `400 AUTH_TOKEN_INVALID`. |
| `POST /auth/email/resend` | `{ email }` | `202` always generic accepted | Generates new token/digest; calls `issue_email_verification_challenge(normalized_email, token_digest) → (should_send: BOOLEAN)`. DB matches exact `normalized_email` + `PENDING_EMAIL`, invalidates prior live challenge, enforces cooldown/limit. Auth service sends raw token **in memory only** to the submitted matching email **only if `should_send = TRUE`** (zero `users` `SELECT`, zero enumeration, never in DB/outbox/logs). Testable via in-memory fake adapter asserting `TRUE → 1 send`, `FALSE → 0 sends`. Rate-limited (`429`). |
| `POST /auth/login` | `{ email, password }` | `200 { user: { id, display_name, account_status, email_verified } }` + **`Set-Cookie`** | Argon2id check in Python. Rejects bad creds, `PENDING_EMAIL`, `SUSPENDED`, `LOCKED`, `DEACTIVATED` with generic `401 AUTH_INVALID_CREDENTIALS`. Calls `create_user_session(user_id, sha256_digest, expected_credential_version)`. Rate-limited (`429`). |
| `POST /auth/logout` | Empty *(cookie identifies session)* | `200` + clears cookie | **Fixes `API v1.0`:** derives session from cookie digest (NOT caller `session_id`). Revokes matched row idempotently. |
| `GET /auth/sessions` | — | `200` list of `{ id, created_at, last_seen_at, idle_expires_at, absolute_expires_at, is_current }` | Authenticated only (own sessions only, `UDR-012 #10`); **never** returns `secret_hash`. |
| `DELETE /auth/sessions/{session_id}` | — | `200` revoked | Authenticated + CSRF (own sessions only, `UDR-012 #10`); revoking another user's session → `404`. |
| `POST /auth/logout-all` | Empty | `200` + clears cookie | Authenticated + CSRF (own sessions only, `UDR-012 #10`); revokes **all** sessions for derived user atomically. |
| `GET /auth/me` | — | `200 { id, display_name, account_status, email_verified }` | `401` if cookie missing/expired/revoked/`credential_version` mismatch. |
| `POST /auth/password/forgot` | `{ email }` | `202` always generic accepted | Generates 30m reset token via `secrets` + 32-B SHA-256 `BYTEA` digest; calls `issue_password_reset_challenge(normalized_email, token_digest) → (should_send: BOOLEAN)`. Sends raw token **in memory only** post-commit to submitted matching email iff `TRUE` (never in DB/outbox/logs; zero `users` `SELECT`). Rate-limited (`429`). |
| `POST /auth/password/reset` | `{ token, new_password }` | `200 { message: "Password updated." }` | Single-use locked consume; updates Argon2id hash, increments `users.credential_version`, **revokes ALL open sessions** atomically. **Never** verifies `PENDING_EMAIL` or reactivates `SUSPENDED`/`LOCKED`/`DEACTIVATED` (`UDR-005`). |

*(Deferred endpoints: `POST /auth/refresh` [Phase 12 mobile], `POST /auth/phone/verify` [deferred].)*

---

## 4. Workspace, Wedding & Family Endpoints (`mmm_app` Pool)

> **Mandatory actor rule (`UDR-004`):** FastAPI passes **only `session_digest` (`BYTEA`, 32 B)** and typed target arguments to business SQL functions inside **one** checked-out SQLAlchemy connection & transaction. **Zero** `actor_user_id` parameters or `SET LOCAL` actor GUCs.

### 4.1 Workspaces & Memberships
| Method & Endpoint | Body | Response | DB Contract & Rules |
|---|---|---|---|
| `POST /workspaces` | `{ display_name }` | `201 { id, display_name, lifecycle_status: "ACTIVE", current_owner_membership_id }` | Calls `create_workspace_with_owner(session_digest, display_name)`. Blocks unverified `PENDING_EMAIL` (`403 AUTH_EMAIL_NOT_VERIFIED`). Creates workspace + active owner membership + pointer + `INITIAL_ASSIGNMENT` history atomically (`CFM-06`). Supports `Idempotency-Key`. |
| `GET /workspaces` | — | `200` paginated list | Only workspaces with authorised membership. |
| `GET /workspaces/{workspace_id}` | — | `200` workspace object | Non-member/`SUSPENDED`/`ENDED` → `404 WORKSPACE_NOT_FOUND`. |
| `PATCH /workspaces/{workspace_id}` | `{ display_name }` | `200` updated | `WORKSPACE_OWNER` only (`COUPLE_ADMIN` excluded, `UDR-012 #11`). |
| `GET /workspaces/{workspace_id}/members` | — | `200` paginated list | Member periods (`ACTIVE`/`SUSPENDED`/`ENDED`). |
| `POST /workspaces/{workspace_id}/members/{membership_id}/suspend` | `{ reason? }` | `200 { id, status: "SUSPENDED" }` | Calls `suspend_workspace_membership`. **Active pointed-to owner → `409 OWNER_MEMBERSHIP_CANNOT_BE_SUSPENDED_OR_ENDED` (`CFM-07`).** **Approved `DFR-16` (2026-12-28):** linked `ACTIVE` `family_memberships` remain `ACTIVE` unchanged (**no** row modification, **no** termination event); effective access denied while `wm.status <> 'ACTIVE'`. |
| `POST /workspaces/{workspace_id}/members/{membership_id}/restore` | `{ reason? }` | `200 { id, status: "ACTIVE" }` | Calls `restore_workspace_membership`. **`ENDED` period → `409 MEMBERSHIP_PERIOD_ENDED` (`CFM-09`).** **Approved `DFR-16` (2026-12-28):** restores effective access eligibility for existing `ACTIVE` `family_memberships` (**no** new row automatically created). |
| `POST /workspaces/{workspace_id}/members/{membership_id}/end` | `{ reason? }` | `200 { id, status: "ENDED" }` | Calls `end_workspace_membership`. **Active owner → `409` (`CFM-07`).** **Approved `DFR-15` Option C (2026-12-28):** linked `ACTIVE` `family_memberships` rows remain `ACTIVE` unchanged (**no** auto-`ENDED`, **no** `WORKSPACE_MEMBERSHIP_ENDED` event); effective access is immediately disabled because `wm.status <> 'ACTIVE'`. |

*(Note on `reason`: `suspend_workspace_membership`, `restore_workspace_membership`, and `end_workspace_membership` accept optional `p_reason`, but because `mmm.operation_contexts` has no `reason` column in v1.0, history triggers currently store `reason = NULL` pending a future approved schema revision.)*

*(Explicitly omitted: `POST /workspaces/{workspace_id}/ownership-transfer` — deferred per `CFM-08`.)*

### 4.2 Weddings & Families
| Method & Endpoint | Body | Response | DB Contract & Rules |
|---|---|---|---|
| `POST /workspaces/{workspace_id}/weddings` | `{ display_name, bride_display_name?, groom_display_name?, wedding_date?, timezone }` | `201 { id, workspace_id, lifecycle_status: "ACTIVE", families: [BRIDE, GROOM] }` | Calls `create_wedding_with_families`. Requires `ACTIVE` workspace (`409` if `INACTIVE`). Atomically creates wedding + settings + exact 1 active `BRIDE` & 1 active `GROOM` family (`CFM-10`). **No** auto-created family memberships or private grants. Supports `Idempotency-Key`. |
| `GET /workspaces/{workspace_id}/weddings` | — | `200` paginated list | Non-member / `ENDED` / `SUSPENDED` WS member → **`404 WORKSPACE_NOT_FOUND`** (anti-enumeration). Otherwise returns only weddings user may view (prevents cross-wedding planner leak). |
| `GET /weddings/{wedding_id}` | — | `200` wedding object | Cross-tenant/unassigned/`ENDED`/`SUSPENDED` WS member → `404 WEDDING_NOT_FOUND`. |
| `PATCH /weddings/{wedding_id}/settings` | `{ default_language?, timezone?, guest_access_enabled? }` | `200` settings | `OWNER`/`COUPLE_ADMIN`. Validates IANA timezone. |
| `GET /weddings/{wedding_id}/families` | — | `200` list (`BRIDE`, `GROOM`) | Metadata only (no private records). |
| `GET /weddings/{wedding_id}/families/{family_id}/memberships` | — | `200` paginated list | Scoped to authorised family/wedding role. |
| `POST /weddings/{wedding_id}/families/{family_id}/memberships` | `{ workspace_membership_id, target_user_id }` | `201 { id, status: "ACTIVE", ... }` | **Fixes `API v1.0`:** requires exact `workspace_membership_id` (`CFM-11`). Calls `add_family_membership`. **Phase 2 scope:** DB function restricts callers to active `WORKSPACE_OWNER` only until Phase 3 (`0003`) introduces scoped `COUPLE_ADMIN` assignment tables (`UDR-012 #7`). Target `workspace_membership` must be `ACTIVE` (same user/workspace); on rejoin, creates a **new** row for the new `workspace_membership_id` (allowed by `UNIQUE (family_id, workspace_membership_id) WHERE status = 'ACTIVE'`; old row stays untouched & inaccessible). Mismatched user/workspace/period → `409`/`422`. |
| `POST /weddings/{wedding_id}/family-memberships/{family_membership_id}/end` | `{ reason? }` | *Deferred pending explicit permission decision* | `UDR-012 #7` approved **adding** members only; direct termination endpoint is **deferred** pending explicit permission decision (**no DB `EXECUTE` grant or runtime path exists**). Independently approved 2026-12-28: `DFR-15` Option C (`ENDED`) and `DFR-16` (`SUSPENDED`) leave linked family rows `ACTIVE` with access disabled via DB/API effective-access predicate. *(Tenant reads via non-`ACTIVE` `wm` return `404` anti-enumeration; workspace-scoped calls lacking an eligible active period return `403`.)* |
| `GET /weddings/{wedding_id}/audit-events` | Query filters | `200` paginated redacted events | Read-only; `WORKSPACE_OWNER` & explicitly scoped `COUPLE_ADMIN` (`UDR-012 #8`); never exposes hashes/tokens/passwords/private PII. |

*(Explicitly omitted: `POST /weddings/{wedding_id}/families` [`family.create` not exposed, `CFM-10`] and family deactivation [`DFR-03`].)*

---

## 5. Validation, Error Codes & Transaction Requirements

- **Key foundation error codes:** `AUTH_INVALID_CREDENTIALS` (`401`), `AUTH_SESSION_EXPIRED` (`401`), `AUTH_TOKEN_INVALID` (`400`/`401`), `AUTH_EMAIL_NOT_VERIFIED` (`403`), `AUTH_ACCOUNT_SUSPENDED` (`401` on login / generic), `CSRF_VALIDATION_FAILED` (`403`), `PERMISSION_DENIED` (`403`), `WORKSPACE_NOT_FOUND` (`404`), `WEDDING_NOT_FOUND` (`404`), `FAMILY_ACCESS_DENIED` (`403`), `OWNER_MEMBERSHIP_CANNOT_BE_SUSPENDED_OR_ENDED` (`409`), `MEMBERSHIP_PERIOD_ENDED` (`409`), `MEMBERSHIP_CONFLICT` (`409`), `WORKSPACE_INACTIVE` (`409`), `IDEMPOTENCY_KEY_REUSED` (`409`), `VALIDATION_ERROR` (`422`), `RATE_LIMITED` (`429`), `INTERNAL_ERROR` (`500`).
- **Transaction rule:** One SQLAlchemy `Session` connection and one explicit DB transaction per business operation. Any exception or deferred constraint failure rolls back idle-activity update, `operation_contexts`, business DML, and history atomically.
- **Retry rule (`TPO-02`):** Retry whole idempotent transactions only on SQLSTATE `40P01` or `40001` (max 3 attempts with bounded jitter).
- **Rate limits (starting defaults, enforced without Redis):** Login `5 / 15 min`, email resend / password forgot `3 / hr`, registration `configurable / IP`. *(Note: API rate limits do NOT stop direct SQL with a stolen DB credential.)*
- **Redaction & audit:** Unhandled errors return generic `500` and log exception type only (preserving Phase 1 `safe_unhandled_errors` middleware behavior). Request/audit logs exclude cookies, `Authorization`, tokens, digests, and passwords.
- **OpenAPI:** Generated from FastAPI (`/docs`, `/openapi.json` enabled in dev; access-controlled or disabled in prod).
