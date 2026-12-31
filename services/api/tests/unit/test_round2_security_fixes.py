"""Regression tests for Release Remediation Round 2 (H-2 and H-5)."""

from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.database import get_auth_db_session
from app.core.email import DisabledEmailSender
from app.core.rate_limit import InMemoryRateLimiter, hash_rate_limit_identifier
from app.core.security import PasswordService
from app.main import create_app


class _FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class _ScalarResult:
    def __init__(self, value: object) -> None:
        self._value = value

    def scalar_one(self) -> object:
        return self._value


class _NoOpAuthSession:
    def execute(self, *args: object, **kwargs: object) -> _ScalarResult:
        return _ScalarResult(False)

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass


def _make_test_app(settings: Settings) -> TestClient:
    app = create_app(
        settings_provider=lambda: settings,
        engine_factory=lambda _: None,
        auth_engine_factory=lambda _: None,
        password_service_factory=lambda: PasswordService(
            PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
        ),
        email_sender_factory=lambda _: DisabledEmailSender(),
    )

    def _fake_session():
        yield _NoOpAuthSession()

    app.dependency_overrides[get_auth_db_session] = _fake_session
    return TestClient(app, client=("127.0.0.1", 50000))


# --- H-2: Single-IP rate-limiter isolation & per-IP protection ---


def test_h2_single_ip_spray_cannot_exhaust_global_capacity_or_evict_other_ips() -> None:
    clock = _FakeClock()
    limiter = InMemoryRateLimiter(clock=clock, max_keys=100, max_keys_per_scope=20)

    attacker_ip = "198.51.100.10"
    legit_ip = "203.0.113.20"

    # Seed an active bucket for the legitimate user first.
    allowed, _ = limiter.check_and_record(
        f"auth:login:email:{legit_ip}:user-legit",
        limit=2,
        window_seconds=900,
        scope=legit_ip,
    )
    assert allowed is True

    # Attacker sprays 100 distinct email keys from one IP.
    attacker_allowed = 0
    attacker_blocked = 0
    for i in range(100):
        ok, retry_after = limiter.check_and_record(
            f"auth:pwreset:email:{attacker_ip}:spray-{i}",
            limit=3,
            window_seconds=3600,
            scope=attacker_ip,
        )
        if ok:
            attacker_allowed += 1
        else:
            attacker_blocked += 1
            assert retry_after >= 1

    assert attacker_allowed == 20
    assert attacker_blocked == 80

    # Legitimate user on another IP is completely unaffected AND active bucket was NOT evicted.
    ok_legit_2, _ = limiter.check_and_record(
        f"auth:login:email:{legit_ip}:user-legit",
        limit=2,
        window_seconds=900,
        scope=legit_ip,
    )
    ok_legit_3, _ = limiter.check_and_record(
        f"auth:login:email:{legit_ip}:user-legit",
        limit=2,
        window_seconds=900,
        scope=legit_ip,
    )
    assert ok_legit_2 is True
    assert ok_legit_3 is False  # Original hit was preserved (not evicted!).

    # A brand-new legitimate IP can still obtain a fresh bucket easily.
    ok_other, _ = limiter.check_and_record(
        "auth:login:email:192.0.2.5:brand-new",
        limit=5,
        window_seconds=900,
        scope="192.0.2.5",
    )
    assert ok_other is True

    # After expiry, attacker's scoped slots are purged cleanly.
    clock.now += 3601.0
    ok_recovered, _ = limiter.check_and_record(
        f"auth:pwreset:email:{attacker_ip}:after-expiry",
        limit=3,
        window_seconds=3600,
        scope=attacker_ip,
    )
    assert ok_recovered is True


def test_h2_email_keyed_routes_enforce_per_ip_limit_and_hash_email_pii() -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        trusted_proxy_hops=1,
        trusted_proxy_ips="127.0.0.1",
        auth_ip_rate_limit_max=5,
        auth_ip_rate_limit_window_seconds=900,
        challenge_rate_limit_max=3,
        challenge_rate_limit_window_seconds=3600,
    )
    with _make_test_app(settings) as client:
        # Attacker sends 6 requests with distinct emails from one IP -> #6 blocked (429).
        statuses = []
        for idx in range(6):
            resp = client.post(
                "/api/v1/auth/password/forgot",
                headers={
                    "Origin": "http://localhost:3000",
                    "X-Forwarded-For": "198.51.100.77",
                },
                json={"email": f"victim-{idx}@example.com"},
            )
            statuses.append(resp.status_code)
        assert statuses == [202, 202, 202, 202, 202, 429]

        # Legitimate user from another IP is NOT locked out.
        legit = client.post(
            "/api/v1/auth/password/forgot",
            headers={
                "Origin": "http://localhost:3000",
                "X-Forwarded-For": "203.0.113.88",
            },
            json={"email": "legit-user@example.com"},
        )
        assert legit.status_code == 202

        # Raw email addresses must NOT appear in rate-limiter bucket keys.
        bucket_keys = list(client.app.state.rate_limiter._buckets.keys())  # type: ignore[attr-defined]
        assert all("victim-" not in key for key in bucket_keys)
        assert all("legit-user@example.com" not in key for key in bucket_keys)
        expected_hash = hash_rate_limit_identifier("legit-user@example.com")
        assert any(expected_hash in key for key in bucket_keys)


# --- H-5: Auth response no-store headers (unrelated routes untouched) ---


def test_h5_auth_routes_emit_no_store_and_health_is_untouched() -> None:
    settings = Settings(_env_file=None, app_env="test")
    with _make_test_app(settings) as client:
        # Unauthenticated /me returns 401 with no-store & pragma no-cache.
        me_resp = client.get("/api/v1/auth/me")
        assert me_resp.status_code == 401
        assert me_resp.headers.get("cache-control") == "no-store"
        assert me_resp.headers.get("pragma") == "no-cache"

        # 202 auth response also carries no-store & pragma no-cache.
        forgot_resp = client.post(
            "/api/v1/auth/password/forgot",
            headers={"Origin": "http://localhost:3000"},
            json={"email": "user@example.com"},
        )
        assert forgot_resp.status_code == 202
        assert forgot_resp.headers.get("cache-control") == "no-store"
        assert forgot_resp.headers.get("pragma") == "no-cache"

        # Non-auth health route is untouched (no forced no-store injected).
        health_resp = client.get("/health/live")
        assert health_resp.status_code == 200
        assert health_resp.headers.get("cache-control") is None
        assert health_resp.headers.get("pragma") is None
