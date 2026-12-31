"""Thread-safe in-memory sliding-window rate limiter for single-process MVP.

Security properties:
- Uses `time.monotonic()` (immune to wall-clock jumps) and `threading.Lock`.
- Purges expired buckets before rejecting new keys when capacity is reached.
- NEVER evicts an active, unexpired security bucket to make room for new keys
  (defends against key-cardinality eviction resetting brute-force counters).
- If capacity is still exhausted after purging expired entries, fails closed
  with `429 RATE_LIMITED` rather than silently resetting active protection.
- Enforces an optional per-scope key-cardinality cap (`max_keys_per_scope`) so
  a single attacker IP spraying distinct email addresses can only saturate its
  own quota and CANNOT exhaust global capacity for other users.

Limitation (UDR-003): Process-local limits reset on restart, are NOT shared
across multiple workers or replicas (NOT production multi-worker protection —
use a distributed store such as Redis before multi-worker/production deployment),
and do NOT stop direct SQL calls made with a stolen `mmm_auth_app` credential.
"""

import hashlib
import math
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from app.core.errors import AppError

DEFAULT_MAX_TRACKED_KEYS = 10_000
DEFAULT_MAX_KEYS_PER_SCOPE = 50


def hash_rate_limit_identifier(value: str) -> str:
    """Hash PII identifiers (e.g. normalized email) before storing in bucket keys."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


@dataclass
class _Bucket:
    hits: deque[float]
    window_seconds: int
    scope: str | None = None


class InMemoryRateLimiter:
    """Bounded sliding-window rate limiter keyed by arbitrary safe identifiers."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = DEFAULT_MAX_TRACKED_KEYS,
        max_keys_per_scope: int = DEFAULT_MAX_KEYS_PER_SCOPE,
    ) -> None:
        self._clock = clock
        self._max_keys = max_keys
        self._max_keys_per_scope = max_keys_per_scope
        self._lock = threading.Lock()
        self._buckets: dict[str, _Bucket] = {}
        self._scope_counts: dict[str, int] = {}

    def _delete_bucket(self, key: str) -> None:
        bucket = self._buckets.pop(key, None)
        if bucket is not None and bucket.scope is not None:
            remaining = self._scope_counts.get(bucket.scope, 1) - 1
            if remaining <= 0:
                self._scope_counts.pop(bucket.scope, None)
            else:
                self._scope_counts[bucket.scope] = remaining

    def _prune_bucket(self, key: str, now: float) -> _Bucket | None:
        bucket = self._buckets.get(key)
        if bucket is None:
            return None
        cutoff = now - bucket.window_seconds
        while bucket.hits and bucket.hits[0] <= cutoff:
            bucket.hits.popleft()
        if not bucket.hits:
            self._delete_bucket(key)
            return None
        return bucket

    def _purge_expired(self, now: float, *, scope: str | None = None) -> None:
        expired_keys: list[str] = []
        for key, bucket in self._buckets.items():
            if scope is not None and bucket.scope != scope:
                continue
            cutoff = now - bucket.window_seconds
            while bucket.hits and bucket.hits[0] <= cutoff:
                bucket.hits.popleft()
            if not bucket.hits:
                expired_keys.append(key)
        for key in expired_keys:
            self._delete_bucket(key)

    def _min_retry_after(self, now: float, *, scope: str | None = None) -> int:
        candidates = [
            (bucket.hits[0] + bucket.window_seconds) - now
            for bucket in self._buckets.values()
            if bucket.hits and (scope is None or bucket.scope == scope)
        ]
        if not candidates:
            return 1
        return max(1, math.ceil(min(candidates)))

    def check_and_record(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
        scope: str | None = None,
    ) -> tuple[bool, int]:
        """Return `(allowed, retry_after_seconds)` and record hit when allowed."""
        now = self._clock()

        with self._lock:
            bucket = self._prune_bucket(key, now)
            if bucket is not None:
                bucket.window_seconds = window_seconds
                cutoff = now - window_seconds
                while bucket.hits and bucket.hits[0] <= cutoff:
                    bucket.hits.popleft()
                if not bucket.hits:
                    self._delete_bucket(key)
                    bucket = None
                elif len(bucket.hits) >= limit:
                    retry_after = max(1, math.ceil((bucket.hits[0] + window_seconds) - now))
                    return False, retry_after

            if bucket is None:
                # Enforce per-scope cap first so one IP cannot fill global capacity.
                if scope is not None:
                    if self._scope_counts.get(scope, 0) >= self._max_keys_per_scope:
                        self._purge_expired(now, scope=scope)
                    if self._scope_counts.get(scope, 0) >= self._max_keys_per_scope:
                        return False, self._min_retry_after(now, scope=scope)

                if len(self._buckets) >= self._max_keys:
                    self._purge_expired(now)
                if len(self._buckets) >= self._max_keys:
                    # Fail closed: never evict active unexpired security buckets.
                    return False, self._min_retry_after(now)

                bucket = _Bucket(hits=deque(), window_seconds=window_seconds, scope=scope)
                self._buckets[key] = bucket
                if scope is not None:
                    self._scope_counts[scope] = self._scope_counts.get(scope, 0) + 1

            bucket.hits.append(now)
            return True, 0

    def enforce(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
        scope: str | None = None,
    ) -> None:
        allowed, retry_after = self.check_and_record(
            key,
            limit=limit,
            window_seconds=window_seconds,
            scope=scope,
        )
        if not allowed:
            raise AppError(
                status_code=429,
                code="RATE_LIMITED",
                message="Too many requests. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )
