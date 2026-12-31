# Make My Marriage — Optional Redis & Caching Architecture v1.0

**Prepared:** 2026-12-29  
**Status:** **PROPOSED EVALUATION — NOT APPROVED; NOT ADDED TO FOUNDATION MIGRATIONS OR `.env`.**  
**Core Principle:** **PostgreSQL `18.7` remains the sole authoritative source of truth.** Redis is strictly **optional**, never stores critical business records, and its complete outage must **never** corrupt data or block core planning/auth/RSVP operations.  
**Constraints Honored:** No Redis installed · No Docker · No packages/code/migrations/`.env` modified · ₹0 additional dev spend target.

---

## 1. Executive Recommendation

**Is Redis required for MVP (`Phases 0–10` / local dev / initial controlled pilot)?**  
**NO.** Do **not** introduce Redis for local development, `M1`–`M5b` pilot, or early modular MVP. PostgreSQL `18.7` (with proper composite indexes, row locks, `operation_contexts`, transactional `outbox_events`, and `idempotency_records`) plus a lightweight in-process Python rate-limiter handles early single-instance MVP cleanly at **₹0 cost and zero extra moving parts**.

**When should Redis be introduced?**  
Only at **Phase 11 (Public Production / Multi-Instance Scaling)** — *triggered by concrete horizontal-scaling or latency measurements* (e.g., ≥2 FastAPI replicas where in-memory rate limits diverge, or measured p95 dashboard/public-website latency > target).

**Minimum optional introduction scope (when triggered in Phase 11):**
1. **Distributed API/login/OTP/guest-link rate limiting** (sliding window / token bucket).
2. **Short-TTL read-through caching** for **published public wedding website payloads** and **non-sensitive aggregate dashboard counters** (zero PII, zero private family finance/guest records).

---

## 2. Assessment Across All 10 Evaluation Dimensions

| # | Area | Verdict | Detailed Assessment & PostgreSQL Alternative |
|---|---|---|---|
| **1** | **API response & dashboard caching** | **Optional (Ph11)** | Public published wedding site (`/w/{slug}`) is ideal read-through cache (high read, low write, zero PII). Private dashboards vary per `(user_id, wedding_id, family_scope)` — cache *only* non-sensitive aggregate summaries with strict scope keys and short TTL (`30–120s`). **Do not** cache private guest contacts, private finance, or unprojected API rows. |
| **2** | **Login, OTP & guest-access rate limiting** | **Best Redis use case (Ph11)** | Single-instance MVP uses in-memory limiter (reset on restart acceptable in local dev) + DB-side resend cooldowns (`email_verification_challenges` / `password_reset_challenges` / `guest_otp_challenges`). Once running **≥2 FastAPI replicas**, Redis atomic `INCR`/`EXPIRE` (or Lua script) enforces shared cross-replica limits accurately. |
| **3** | **Temporary OTP challenge & verification state** | **DO NOT use Redis alone** | Challenges (`email_verification_challenges`, `password_reset_challenges`, `guest_otp_challenges`) enforce single-use consumption, attempt counters, and auditability under `FOR UPDATE` locks in **PostgreSQL** (`0001`, `0007`). Putting sole OTP state in Redis loses durability on restart/eviction and risks replay bugs. |
| **4** | **Session & token-related caching** | **High risk — Avoid in MVP** | **Never** treat Redis as authoritative session store. Our `UDR-004`/`UDR-005` contract **requires** DB validation of `revoked_at`, `idle_expires_at`, `absolute_expires_at`, and `credential_version` inside PostgreSQL business functions anyway — caching sessions in Redis cannot skip that DB check without breaking `DFR-15`/`DFR-16` and concurrent logout/reset invalidation! |
| **5** | **Background job coordination** | **DO NOT use Redis** | Use PostgreSQL transactional **`outbox_events`** + **`background_jobs`** (`SELECT ... FOR UPDATE SKIP LOCKED` with leases, `attempt_count`, `job_dead_letters`). Critical emails, invitations, and reminders must commit atomically with the business mutation — Redis Pub/Sub or unpersisted Redis queues lose messages on crash. *(At extreme scale in Ph12+, evaluate **AWS SQS** paired with PG outbox — see §6.)* |
| **6** | **Real-time collaboration, presence & notifications** | **Deferred (`SDD §27.1`)** | WebSockets/SSE/presence are explicitly deferred post-MVP. If added in Phase 12, Redis Pub/Sub may fan out **ephemeral UI invalidation hints** (`"refresh wedding dashboard"`) across API nodes — **never** durable business notifications. |
| **7** | **Distributed locks & concurrency control** | **DO NOT use Redis** | PostgreSQL row locks (`FOR UPDATE`/`FOR SHARE`), unique/partial indexes, deferred triggers, and `READ COMMITTED` serialization (`TPO-03`) are strictly safer than Redis Redlock (which is vulnerable to clock drift/GC pauses and cannot roll back DB transactions atomically). |
| **8** | **Cache invalidation & tenant isolation** | **Mandatory rules if enabled** | Every tenant key **must** embed `ws:{workspace_id}:w:{wedding_id}` (and `u:{user_id}` / `f:{family_id}` where scoped). Invalidate explicitly **post-commit** (never inside uncommitted tx). Include `policy_version` or `epoch` token in keys so permission/publish changes instantly orphan stale keys. |
| **9** | **Redis outage behaviour & graceful degradation** | **Fail-safe contract** | Wrap Redis behind thin `CachePort` + `RateLimitPort` with short timeouts (**100–250 ms**). **Read cache outage:** log warning, bypass cache, read PostgreSQL directly (zero data loss, zero 500s). **Rate-limit outage:** login/OTP/guest-redeem fall back to **DB-backed cooldown/in-process cap** (fail *closed/throttled* for high-risk auth endpoints, never unlimited open brute-force!). |
| **10** | **Sensitivity, TTLs, eviction, persistence & monitoring** | **Strict hygiene** | **Zero** passwords, cookies, raw tokens, SHA-256 digests, OTPs, guest phones/emails/addresses, allergies, medical incidents, private finance, or presigned URLs in Redis. `maxmemory-policy allkeys-lru` (or `volatile-ttl` for dedicated rate-limit DB); persistence **disabled (`save ""`, `appendonly no`)** for pure ephemeral cache (or RDB optional only if rate-limit continuity desired). Monitor hit ratio, evictions, latency, memory %, connection count, error/fallback count. |

---

## 3. Redis Use-Case Matrix

| Use Case | Priority | Recommended Backend | Target Phase | Stores Critical State? |
|---|---|---|---|---|
| API rate limiting (login, OTP, reset, guest link, public site) | High (multi-node) | In-memory + DB cooldowns (MVP) → **Redis** (multi-replica) | Ph11 | No |
| Published public wedding website JSON (`/w/{slug}`) | Medium | Next.js / HTTP cache (MVP) → **Redis** (high traffic) | Ph11 | No |
| Non-sensitive wedding dashboard aggregates (counts only) | Low–Medium | PG indexed queries (MVP) → **Redis** (measured >p95) | Ph11 | No |
| Auth sessions / revocation / `credential_version` | Do NOT move | **PostgreSQL (`user_sessions`) ONLY** | Ph2 (`0001`) | **YES** |
| OTP / email verify / password reset challenges | Do NOT move | **PostgreSQL ONLY** | Ph2 / Ph6b | **YES** |
| Idempotency keys (`Idempotency-Key`) | Do NOT move | **PostgreSQL (`idempotency_records`) ONLY** | Ph4 (`0004`) | **YES** |
| Outbox / invitation delivery / notifications / jobs | Do NOT move | **PostgreSQL (`outbox_events`, `background_jobs`)** *(optional SQS later)* | Ph6b / Ph9 | **YES** |
| Distributed locks (owner, quota, approvals, RSVP) | Do NOT move | **PostgreSQL row locks / constraints ONLY** | All | **YES** |
| Ephemeral WebSocket presence / UI refresh hints | Low (Future) | **Redis Pub/Sub** (hint only, re-fetch from PG) | Ph12 | No |

---

## 4. Key Naming Conventions, TTL & Eviction Policy

```text
# Pattern: mmm:{env}:{purpose}:{scope...}:{id}[:v{epoch}]
mmm:{env}:rl:login:ip:{ip_hmac}                         # TTL 900s (15 min)
mmm:{env}:rl:login:acct:{email_hmac}                    # TTL 900s (15 min)
mmm:{env}:rl:otp:link:{link_id}                         # TTL 3600s (1 hr)
mmm:{env}:rl:guest_redeem:ip:{ip_hmac}                  # TTL 60s–3600s
mmm:{env}:pub:site:w:{wedding_id}:v{pub_version}        # TTL 300s (5 min)
mmm:{env}:dash:agg:ws:{workspace_id}:w:{wedding_id}:f:{family_id|shared}:pv{policy_ver}   # TTL 60s
mmm:{env}:epoch:w:{wedding_id}                          # Monotonic cache-busting counter (TTL 86400s)
```
- **Never** embed raw emails, phones, tokens, or digests in Redis key names — use HMAC-SHA256 with server secret (`{ip_hmac}`, `{email_hmac}`).
- **Eviction:** `allkeys-lru` for cache instance; if rate limiting shares Redis, put keys in a dedicated logical instance/size budget with monitoring so cache churn does not evict active brute-force counters (prefer `volatile-lru` with explicit TTL on every key).

---

## 5. Cache Invalidation Strategy

1. **Epoch / version-bump invalidation (preferred over `KEYS *` / `SCAN`):** Increment `mmm:{env}:epoch:w:{wedding_id}` (or include `wedding_websites.published_version` / `access_policies.version`) **after `COMMIT`**. Old keys expire naturally via short TTL.
2. **Explicit post-commit delete** for deterministic items (e.g., unpublishing a wedding website immediately deletes `mmm:{env}:pub:site:w:{wedding_id}:v{n}` — plus short TTL ceiling `300s` guards against missed invalidation).
3. **Never invalidate inside an uncommitted DB transaction** (rolled-back edits would poison cache).
4. **Never rely solely on cache invalidation for security:** Permission denials, revoked sessions, `DFR-15`/`DFR-16`, private family checks, and unpublished website blocks always execute against PostgreSQL.

---

## 6. Security, Network Isolation & Responsibility Matrix

### 6.1 Security & Network Rules (If Deployed in Ph11)
- **Private VPC / subnet ONLY** — zero public IP or open port `6379`.
- **TLS in transit (`rediss://`)** + **Redis AUTH / ACLs** (disable `FLUSHALL`, `CONFIG`, `DEBUG`, `SCRIPT` for app user; minimal `GET`/`SET`/`DEL`/`INCR`/`EXPIRE`/`EVALSHA`).
- Encryption at rest (managed cloud option) + zero PII/secrets inside values (defence in depth).
- **Local dev:** Redis **not installed / disabled (`MMM_REDIS_ENABLED=false`)** — use `InMemoryCacheAdapter` & `InMemoryRateLimitAdapter` (`₹0`, no Docker, no Windows Redis binary hassles).
- **Cloud deployment options (Ph11+):** AWS ElastiCache for Valkey/Redis (private subnet, `cache.t4g.micro` single node ≈ US\$12–15/mo non-HA or Multi-AZ higher) or managed Valkey/Redis inside chosen cloud provider (verify India `ap-south-1` residency, `DFR-13`).

### 6.2 Redis vs PostgreSQL vs AWS SQS Responsibility Matrix
| Responsibility | **PostgreSQL `18.7`** | **Optional Redis** | **Optional AWS SQS (Ph12+ scale)** |
|---|---|---|---|
| Authoritative business data (RSVP, finance, audit, auth, permissions) | **SOLE OWNER** | Forbidden | Forbidden |
| Transactional outbox (atomic w/ business DML) | **SOLE OWNER** | Forbidden | Relay target only (never replaces outbox) |
| Durable background jobs (small–medium scale) | **OWNER (`FOR UPDATE SKIP LOCKED`)** | Forbidden | Optional relay for massive fan-out (e.g., 50k bulk WhatsApp sends) |
| Ephemeral rate limiting (single node) | Cooldown checks | Optional (In-memory OK) | N/A |
| Ephemeral rate limiting (multi-node) | Fallback cooldowns | **OWNER** | N/A |
| Read-through cache (public site / non-PII counts) | Source on miss | **OWNER** | N/A |
| Distributed locks / uniqueness / SoD | **SOLE OWNER** | Forbidden | Forbidden |
| Ephemeral pub/sub UI hints (future WebSockets) | Never | **OWNER** | Not suitable (too high latency) |

### 6.3 Cost & Operational Complexity Assessment
- **MVP / Local / Pilot (`Ph0–Ph10`):** **₹0 / zero ops overhead** by **not** adding Redis.
- **Public Multi-Instance Production (`Ph11+`):** Adding managed Redis/Valkey adds ~\$12–35/mo + VPC/TLS/ACL/monitoring maintenance, justified **only** when replica count ≥2 or profiling proves PostgreSQL read caching is needed.
