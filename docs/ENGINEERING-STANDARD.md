# Make My Marriage — Engineering Standard

**Status:** Active baseline (approved 2026-12-29)  
**Scope:** Code structure, API contracts, security, testing, and review rules across `apps/web` and `services/api`.  
**Non-duplication rule:** Product scope, architecture decisions, database schemas, permission matrices, and API endpoint lists remain authoritative in their existing documents under `docs/`.

---

## 1. Frontend Architecture & Component Conventions (`apps/web/src/`)

- **Server Components by default:** Keep pages, layouts, and static editorial sections as Server Components. Add `"use client"` **only** to leaf components that require hooks, browser APIs, event handlers, or motion.
- **Directory structure:**
  - `app/` — Next.js App Router pages, route handlers, `error.tsx`, `not-found.tsx`, `loading.tsx`.
  - `components/ui/` — Reusable accessible primitives (`Button`, `buttonClasses`, `Input`, `PasswordInput`, `Card`, `Alert`, `Spinner`). Keep stateless primitives free of `"use client"`.
  - `components/layout/` — App shell, header/footer, providers (`MotionProvider`).
  - `components/<feature>/` — Feature-scoped interactive components.
  - `lib/server-*.ts` — Server-only helpers (e.g., `server-config.ts`, `proxy.ts`). Guard against browser import; never expose internal URLs with `NEXT_PUBLIC_`.
  - `lib/api-client.ts` — Browser-safe typed client for same-origin `/api/v1/*` requests.
- **Design tokens & CSS:** Use `@theme inline` tokens in `globals.css` (Stitch palette & `next/font/google` variables). Avoid hardcoded hex values in components. Respect `prefers-reduced-motion: reduce`.
- **Accessibility:** Never nest interactive elements (`<a>` inside `<button>` or vice versa). Wire form labels, `aria-invalid`, `aria-describedby`, `role="alert"` errors, `aria-controls`, `aria-expanded`, and `Escape` dismissal for drawers/menus.

---

## 2. Backend Modular Monolith Conventions (`services/api/app/`)

- **Directory structure:**
  - `core/` — Shared infrastructure (`config.py`, `auth_config.py`, `migration_config.py`, `database.py`, `migration_guard.py`, `security.py`, `errors.py`, `envelope.py`, `csrf.py`, `rate_limit.py`, `email.py`).
  - `db/` — Declarative `Base`, SQLAlchemy models registered explicitly, Alembic migrations (`<= 32`-character revision IDs).
  - `modules/<domain>/` — Vertical feature slice (`schemas.py`, `service.py`, `router.py`).
- **Pragmatic layering:** Keep HTTP handling in `router.py` and orchestration/validation/error mapping in `service.py`. **Do not** create empty pass-through Repository classes when PostgreSQL `SECURITY DEFINER` RPCs are already the data boundary; add a `repository.py` only when reusable multi-query SQL or swappable storage backends add genuine value.
- **Database & role boundaries:** Preserve the approved 7-role PostgreSQL model (`mmm_app`, `mmm_auth_app`, `mmm_migrator` strictly separated). Alembic is the sole schema DDL authority.

---

## 3. Naming & Coding Standards

- **TypeScript (`strict: true`):** `PascalCase` components/types, `camelCase` functions/vars, `kebab-case` routes/URLs. Zero `any`, `@ts-ignore`, `@ts-expect-error`, `dangerouslySetInnerHTML`, or `console.*` leaks.
- **Python 3.12+:** Full type hints, `snake_case`, Ruff `E/F/I/UP` (`line-length = 100`). Pydantic 2 strict request/response DTOs. Zero bare `except` blocks, zero `print()`, zero unmotivated `# type: ignore`.

---

## 4. API Contract, Error Handling & Logging

- **Versioning & envelope:** All product endpoints under `/api/v1` use `{ success: true, data, meta: { request_id, ... } }` or `{ success: false, error: { code, message, details }, meta: { request_id } }` (`/health/*` probe routes remain minimal).
- **Identifiers & time:** UUID primary keys, ISO 8601 UTC (`Z`) timestamps, `NUMERIC` + ISO 4217 currency for money (never float).
- **Status semantics:** `400` malformed/invalid token, `401` unauthenticated, `403` forbidden/CSRF, `404` absent or concealed cross-tenant resource, `409` invariant/state conflict, `412` stale optimistic lock, `413` payload too large, `422` validation failure, `429` rate limited, `502`/`504` upstream failure/timeout.
- **Validation & error safety:** Strip plaintext passwords, tokens, and sensitive inputs from `422` responses, logs, and exception messages.
- **Observability:** Propagate `X-Request-ID` end to end. Structured logs include request ID, method, route template, status, and duration — **never** cookies, raw tokens, SHA-256 digests, passwords, or token-bearing URLs.

---

## 5. Security Baseline

- Same-origin `/api/v1` proxy forwards only allowlisted headers, enforces streaming byte caps (distinct JSON vs future upload limits), preserves multiple `Set-Cookie` headers via `getSetCookie()`, sanitizes redirect `Location` headers, and times out safely.
- Browser security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `CSP frame-ancestors 'none'`, `Permissions-Policy`, `Referrer-Policy: no-referrer` on token URLs).
- Cookie-only web sessions (`HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` on HTTPS/prod) + double-submit `X-CSRF-Token` + `Origin` check.
- Local dev email sink must fail closed outside explicitly opted-in development mode. **Raw token-bearing URLs must never appear in shared screenshots, chat logs, issues, or reports.**
- Never commit `.env` files, real credentials, personal filesystem paths, or unsanitised source PDFs (`HYG-01`).

---

## 6. Testing Pyramid

1. **Unit tests:** Pure logic (validation, crypto, CSRF, rate limits, envelope/error mapping, config guards).
2. **Proxy & component tests:** Edge cases (`413`, streaming caps, `504`, `HEAD`, `204`, redirects, malformed JSON/cookies, a11y/keyboard) executed in CI via `npm test`.
3. **Database integration tests:** Disposable `make_my_marriage_test_<run_id>` PG `18.7` databases only (privileges, triggers, concurrency races, rollbacks). Never target `make_my_marriage_dev`.
4. **API integration & security tests:** Positive + negative matrices (auth, authz, CSRF, anti-enumeration `404`/`202`, redaction).
5. **E2E tests:** Critical user journeys verified in a real browser (responsive `375px`/`768px`/`1280px`, keyboard focus, reduced motion).

---

## 7. Code Review Checklist & Definition of Done

**Code review checklist:**
- [ ] Only files scoped to the active feature were modified.
- [ ] No nested interactive HTML, unnecessary `"use client"`, or server/client module bleed.
- [ ] No hardcoded secrets, personal paths, unapproved dependencies, or unapproved schema changes.
- [ ] All error paths return safe envelopes with zero secret/input leakage.
- [ ] Every new test actually runs in CI or a documented gate (never silently disabled).

**Definition of Done (per feature):**
1. Acceptance criteria met against approved documentation.
2. Migrations/privileges verified on a disposable DB (if schema changed).
3. Lint, typecheck, format, unit, proxy, integration, and security checks pass with recorded output.
4. Responsive UI, keyboard navigation, and reduced-motion behavior verified with actual evidence.
5. Open debt and security limitations stated honestly — never claim production readiness without evidence.
6. Explicit user acceptance obtained before starting the next feature.
