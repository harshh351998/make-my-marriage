# Make My Marriage — Alembic Migration, Security & Testing Strategy v1.0

**Prepared:** 2026-12-29  
**Status:** **DESIGN SPECIFICATION — NOT EXECUTED.**  
**Core Rule:** **Alembic (`services/api/alembic/`) is the sole schema DDL authority.** Never execute manual DDL in `psql` or pgAdmin against project databases. Never deploy revisions against PostgreSQL 14 (`5432`) or 19 (`5433`).

---

## 1. Alembic Revision Sequence & Dependency Graph

```text
0001_foundation_identity_auth                 [Ph2 — WRITTEN, offline-verified, NOT applied to PG 18.7]
   │
   ▼
0002_foundation_workspace_wedding_family      [Ph2 — WRITTEN, offline-verified, NOT applied to PG 18.7]
   │                                          ──► GATE: [M1] Live Disposable PG 18.7 Isolation & Concurrency Proof
   ▼
0003_authz_core                               [Ph3 — PROPOSED, awaits ARCH-DEC-06/07 + audit/add_fm sign-off]
   │                                          ──► GATE: [M2] Verified Auth, Session & AuthZ Flow
   ▼
0004_lifecycle_idempotency_planner            [Ph4 — PROPOSED, awaits ARCH-DEC-02/03]
   │                                          ──► GATE: [M3] Multi-Wedding, Lifecycle, Planner & Family Privacy
   ├───────────────────────────────────┐
   ▼                                   ▼
0005_events_venues_tasks_media        0006_guests_households        [Ph5 & Ph6a — parallel safe after 0004!]
   │  (awaits ARCH-DEC-04/05)            │  (awaits DFR-08 crypto)
   ▼  [M4: Events/Schedules]             │
   └─────────────────┬───────────────────┘
                     ▼
            0007_invitations_rsvp_outbox      [Ph6b — awaits DFR-08, ARCH-DEC-08/09]
                     │                        ──► [M5a] Synthetic-Data Pilot Gate
                     │                        ──► [M5b] Real-Data Pilot Gate (HARD-BLOCKED by UDR-003!)
      ┌──────────────┼──────────────┬─────────────────┐
      ▼              ▼              ▼                 ▼
0008_finance_    0009_website_  0010_comms_       0011_checkin_
vendors_catering portal_media   consent_exports   incidents
[Ph7 — DFR-09,   [Ph8 — DFR-10] [Ph9 — DFR-11,    [Ph10 — DFR-12]
 ARCH-DEC-01]                    ARCH-DEC-08]
      └──────────────┴──────────────┴─────────────────┘
                     │
                     ▼
            0012_privacy_support              [Ph11 — awaits DFR-06/13, ARCH-DEC-10, UDR-003 prod]
                     │
                     ▼
            0013+ (Phase 12: Mobile, MFA, R2/R3/Future — separate approved revisions per feature)
```

*(Note on `0005` + `0006` parallel branch: Alembic requires a single linear head when upgrading sequentially unless branch labels are explicitly configured. **Recommended:** keep revisions **strictly linear** by filename order `0005 → 0006 → 0007` when merging to `main`, even though `0006` schema work and PR drafting run in parallel with `0005`.)*

---

## 2. Upgrade & Downgrade Governance Rules

1. **PG 18.7 Temporary Elevation Window (Mandatory per Revision):**
   - Connect via `MigrationSettings` (`mmm_migrator`), verify `session_user = 'mmm_migrator'`, `port = 5434`, `current_database() NOT IN (...)`, PostgreSQL major version `18`.
   - Grant temporary `SET TRUE, INHERIT FALSE, ADMIN FALSE` edges + temporary schema `CREATE` to function owners receiving new/replaced functions in that revision.
   - Apply explicit `REVOKE ALL` / `GRANT EXECUTE` **BEFORE** `ALTER FUNCTION ... OWNER TO <owner>` (`INHERIT FALSE` safety in PG 18.7).
   - Revoke all temporary edges & schema `CREATE` immediately after, then independently verify `pg_auth_members` (0 edges) and `pg_namespace.nspacl` (exact 5-role baseline `USAGE`, zero extra `CREATE`).
2. **One Phase = One Cohesive Revision (Never One Giant Migration):**
   - Keeps lock times short, code reviews auditable, and rollback boundaries clean.
3. **Explicit DDL Only (No Blind Autogenerate):**
   - Hand-author or review every `CHECK`, partial unique index, deferred FK, trigger, `SECURITY DEFINER` function (`SET search_path = pg_catalog, mmm, pg_temp`), ownership transfer, and ACL inside the Alembic file.
4. **Downgrade Safety Rules:**
   - **Disposable test DBs:** Every revision must prove `upgrade → downgrade → upgrade` cleanly inside the temporary elevation window (note: dropping functions owned by `mmm_operation_executor`/`mmm_auth_executor`/`mmm_history_writer` requires temporary `SET ROLE`).
   - **Data-bearing revisions (`0003+`):** Guard `downgrade()` with an explicit row-count check on assignment/audit/financial/RSVP tables — raise an exception if meaningful data exists unless running on a verified disposable test DB.
   - **Dev (`make_my_marriage_dev`) & Production:** Prefer **forward-fix migrations** over destructive `downgrade()`. Never drop tables holding real personal/financial/audit records without backup + tested restore.

---

## 3. Mandatory 6-Stage Review & Test Pipeline per Revision

| Stage | Action | Tool / Environment | Pass Gate |
|---|---|---|---|
| **1. Offline Static Review** | Check PKs/FKs/composite tenant anchors, `VARCHAR + CHECK`, `NUMERIC`, `BYTEA(32)`, zero `actor_user_id`, fixed `search_path`, ACL ordering (`REVOKE/GRANT` before `OWNER TO`), 63-byte PG identifier limit, zero secrets | `ruff check`, `ruff format --check`, SQLAlchemy model parity unit tests | 0 errors |
| **2. Offline SQL Generation** | Generate full SQL script via `alembic upgrade <prev>:<rev> --sql` and inspect every emitted statement against the phase physical spec | Offline Alembic (`--sql`, zero DB connection!) | Reviewed line-by-line |
| **3. Disposable PG 18.7 Migration Test** | Run `upgrade head` on uniquely named `make_my_marriage_test_<run_id>` (stamped with `COMMENT`, **never** `make_my_marriage_dev`). Verify catalog owners, `prosecdef`, `proconfig`, ACLs, `PUBLIC` revocation, temp-grant cleanup | Native Windows PG `18.7:5434` (`d6_d7_check.ps1` pattern) | `TEST_STATUS=PASS` **AND** `CLEANUP_STATUS=PASS` |
| **4. Security & Negative Privilege Suite** | Direct SQL as `mmm_app`, `mmm_auth_app`, and `PUBLIC` asserting denied DML, denied cross-role function `EXECUTE`, denied `SET ROLE`, forged GUC ignored, cross-tenant/cross-wedding/cross-family `404`/`403` | Pytest integration tests | 100% denials pass |
| **5. Two-Session `READ COMMITTED` Concurrency Suite** | Independent DB connections racing owner suspend/end, duplicate token consume, logout vs op, `DFR-15`/`16` races, quota reservation, quorum self-approval, `SKIP LOCKED` worker claim, idempotency replay | Pytest integration tests | Exact deterministic outcomes, zero leaks |
| **6. Dev DB Application & Evidence** | **Only after** separate user approval post-disposable PASS: apply exact revision to `make_my_marriage_dev`, verify `mmm.alembic_version`, `pg_auth_members`, `pg_namespace.nspacl`, record operator log | Manual authorized run | Signed migration evidence sheet |

---

## 4. Database Security Verification Checklist (Re-run Every Revision)
1. Exact 7 `mmm_*` roles exist (`NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOBYPASSRLS`).
2. `pg_auth_members` has **zero** edges involving any `mmm_*` role outside an active elevation window.
3. `pg_database.datacl` & `pg_namespace.nspacl` confirm `PUBLIC` has zero `CONNECT`/`TEMP`/`CREATE`/`USAGE`.
4. Schema `mmm` baseline `USAGE` grantees **exact match**: `mmm_app`, `mmm_auth_app`, `mmm_operation_executor`, `mmm_auth_executor`, `mmm_history_writer`.
5. Zero tables/functions owned by `postgres`, `mmm_migrator`, `mmm_app`, or `mmm_auth_app`.
6. Every `SECURITY DEFINER` function has `search_path=pg_catalog, mmm, pg_temp` and zero `PUBLIC` `EXECUTE`.
7. Zero raw tokens, cookies, OTPs, passwords, AWS keys, or SHA-256 digests logged in SQL/app/exception output.
8. On any pre-drop cleanup verification failure in disposable test runs, **preserve the disposable DB** for inspection (no `CASCADE`, never print `PASS`).

---

## 5. Complete Phase-to-Migration Evidence Summary
| Phase | Revision | Tables Added | Cumulative Tables | Live Status |
|---|---|---:|---:|---|
| Ph2 | `0001_foundation_identity_auth` | 4 | 4 | Written (offline verified) — **NOT applied** |
| Ph2 | `0002_foundation_workspace_wedding_family` | 11 | 15 | Written (offline verified) — **NOT applied** |
| Ph3 | `0003_authz_core` | 11 | 26 | **Proposed spec ready** |
| Ph4 | `0004_lifecycle_idempotency_planner` | 8 | 34 | **Proposed spec ready** |
| Ph5 | `0005_events_venues_tasks_media` | 15 | 49 | **Proposed spec ready** |
| Ph6a | `0006_guests_households` | 11 | 60 | **Proposed spec ready** |
| Ph6b | `0007_invitations_rsvp_outbox` | 14 | 74 | **Proposed spec ready** |
| Ph7 | `0008_finance_vendors_catering` | 31 | 105 | **Proposed spec ready** |
| Ph8 | `0009_website_portal_media` | 17 | 122 | **Proposed spec ready** |
| Ph9 | `0010_comms_consent_exports` | 15 | 137 | **Proposed spec ready** |
| Ph10 | `0011_checkin_incidents` | 14 | 151 | **Proposed spec ready** |
| Ph11 | `0012_privacy_support` | 7 | 158 | **Proposed spec ready** |
| Ph12 | `0013+` (Mobile/MFA/R2/R3/Future) | TBD | TBD | Deferred (no DDL spec yet) |

*(Note: Table counts reflect the proposed canonical specs; exact counts adjust based on your `ARCH-DEC-01`–`10` approvals.)*
