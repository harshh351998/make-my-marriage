"""Runtime application configuration and security guardrails."""

import ipaddress
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

_API_DIR = Path(__file__).resolve().parents[2]
_REPOSITORY_ROOT = _API_DIR.parents[1]
_ENV_FILES = (_REPOSITORY_ROOT / ".env", _API_DIR / ".env")

_DISALLOWED_RUNTIME_USERS = frozenset(
    {
        "postgres",
        "mmm_migrator",
        "mmm_auth_app",
        "mmm_schema_owner",
        "mmm_operation_executor",
        "mmm_auth_executor",
        "mmm_history_writer",
    }
)

AppEnv = Literal["development", "test", "staging", "production"]
EmailAdapterMode = Literal["disabled", "console", "gmail_smtp", "brevo"]


def canonicalize_ip_address(value: str) -> str:
    """Parse and canonicalize an IPv4/IPv6 string (unwrapping IPv4-mapped IPv6)."""
    parsed = ipaddress.ip_address(value.strip())
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        return str(parsed.ipv4_mapped)
    return str(parsed)


class Settings(BaseSettings):
    """Settings for FastAPI and its normal runtime database role only."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        env_prefix="MMM_",
        extra="ignore",
    )

    app_env: AppEnv = "development"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)

    # Business runtime database (mmm_app only)
    db_host: str = "127.0.0.1"
    db_port: int = Field(default=5434, ge=1, le=65535)
    db_name: str = "make_my_marriage_dev"
    db_user: str = "mmm_app"
    db_password: SecretStr | None = None

    # Database timeout guardrails (applied to both runtime and auth pools)
    db_connect_timeout_seconds: int = Field(default=5, ge=1, le=30)
    db_statement_timeout_ms: int = Field(default=10_000, ge=100, le=60_000)
    db_lock_timeout_ms: int = Field(default=3_000, ge=100, le=30_000)

    # Browser origin & cookie security
    web_origin: str = "http://localhost:3000"
    cookie_secure: bool | None = None
    session_max_age_seconds: int = Field(default=604_800, ge=60, le=604_800)

    # Trusted proxy configuration for client IP extraction (validated & canonicalized)
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)
    trusted_proxy_ips: str = "127.0.0.1,::1"

    # Email delivery configuration (fail-closed; never falls back silently to console)
    email_adapter: EmailAdapterMode = "disabled"
    dev_email_sink_enabled: bool = False
    email_from_address: str | None = None
    email_from_name: str = "Make My Marriage"
    # Provider-neutral timeout for HTTP/API adapters (e.g. Brevo); Gmail keeps its SMTP setting.
    email_timeout_seconds: float = Field(default=10.0, gt=0.0, le=60.0)
    email_smtp_timeout_seconds: float = Field(default=10.0, gt=0.0, le=60.0)

    # Gmail SMTP (local development only; credentials belong in Git-ignored .env)
    gmail_smtp_host: str = "smtp.gmail.com"
    gmail_smtp_port: int = Field(default=587, ge=1, le=65535)
    gmail_smtp_username: str | None = None
    gmail_smtp_app_password: SecretStr | None = None

    # Brevo transactional email API (credentials belong in Git-ignored .env)
    brevo_api_url: str = "https://api.brevo.com/v3/smtp/email"
    brevo_api_key: SecretStr | None = None

    # Keyed HMAC-SHA256 secret for 6-digit email OTP digests (OD-A01).
    # Mandatory (>= 32 chars) in staging/production; optional ephemeral in dev/test.
    otp_hmac_key: SecretStr | None = None

    # API-layer rate limits (separate from 0001/0002a DB 1-minute cooldown)
    login_rate_limit_max: int = Field(default=5, ge=1, le=100)
    login_rate_limit_window_seconds: int = Field(default=900, ge=10, le=86_400)
    challenge_rate_limit_max: int = Field(default=3, ge=1, le=100)
    challenge_rate_limit_window_seconds: int = Field(default=3_600, ge=10, le=86_400)
    otp_verify_rate_limit_max: int = Field(default=10, ge=1, le=100)
    otp_verify_rate_limit_window_seconds: int = Field(default=900, ge=10, le=86_400)
    register_rate_limit_max: int = Field(default=10, ge=1, le=1_000)
    register_rate_limit_window_seconds: int = Field(default=3_600, ge=10, le=86_400)
    # Per-IP outer limit guarding email-keyed auth routes against key-spray exhaustion (H-2).
    auth_ip_rate_limit_max: int = Field(default=30, ge=5, le=1_000)
    auth_ip_rate_limit_window_seconds: int = Field(default=900, ge=10, le=86_400)

    @field_validator("db_user")
    @classmethod
    def validate_db_user(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("MMM_DB_USER must not be empty")
        if normalized.lower() in _DISALLOWED_RUNTIME_USERS:
            raise ValueError(f"MMM_DB_USER cannot use role {normalized!r}; use mmm_app")
        return normalized

    @field_validator("web_origin")
    @classmethod
    def validate_web_origin(cls, value: str) -> str:
        raw = value.strip()
        if not raw or raw == "*":
            raise ValueError("MMM_WEB_ORIGIN must be an explicit http(s) origin")
        parsed = urlsplit(raw)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("MMM_WEB_ORIGIN must use http or https with an explicit host")
        if parsed.username or parsed.password:
            raise ValueError("MMM_WEB_ORIGIN must not contain credentials")
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            raise ValueError("MMM_WEB_ORIGIN must not contain a path, query, or fragment")
        return f"{parsed.scheme}://{parsed.netloc}".lower()

    @field_validator("trusted_proxy_ips")
    @classmethod
    def validate_trusted_proxy_ips(cls, value: str) -> str:
        canonical: list[str] = []
        seen: set[str] = set()
        for entry in value.split(","):
            stripped = entry.strip()
            if not stripped:
                continue
            try:
                norm = canonicalize_ip_address(stripped)
            except ValueError as exc:
                raise ValueError(
                    f"MMM_TRUSTED_PROXY_IPS contains invalid IP address: {stripped!r}"
                ) from exc
            if norm not in seen:
                seen.add(norm)
                canonical.append(norm)
        return ",".join(canonical)

    @model_validator(mode="after")
    def validate_environment_security_rules(self) -> "Settings":
        # Console email sink is allowed ONLY in local development with explicit opt-in.
        if self.email_adapter == "console" and (
            self.app_env != "development" or not self.dev_email_sink_enabled
        ):
            raise ValueError(
                "Console email adapter requires MMM_APP_ENV='development' "
                "and MMM_DEV_EMAIL_SINK_ENABLED=true"
            )

        # Gmail SMTP fails closed when any required setting is missing or unsafe.
        if self.email_adapter == "gmail_smtp":
            missing: list[str] = []
            from_addr = (self.email_from_address or "").strip()
            smtp_user = (self.gmail_smtp_username or "").strip()
            smtp_host = self.gmail_smtp_host.strip()
            raw_pw = (
                self.gmail_smtp_app_password.get_secret_value()
                if self.gmail_smtp_app_password is not None
                else ""
            )
            cleaned_pw = "".join(raw_pw.split())

            if not from_addr or "@" not in from_addr:
                missing.append("MMM_EMAIL_FROM_ADDRESS")
            if not smtp_user or "@" not in smtp_user:
                missing.append("MMM_GMAIL_SMTP_USERNAME")
            if not cleaned_pw:
                missing.append("MMM_GMAIL_SMTP_APP_PASSWORD")
            if not smtp_host:
                missing.append("MMM_GMAIL_SMTP_HOST")
            if missing:
                raise ValueError(
                    f"Gmail SMTP adapter configuration is incomplete: {', '.join(missing)}"
                )
            if smtp_host.lower() == "smtp.gmail.com" and self.gmail_smtp_port != 587:
                raise ValueError("Gmail SMTP requires port 587 with STARTTLS.")
            if any(
                ch in value
                for value in (from_addr, smtp_user, smtp_host, self.email_from_name)
                for ch in ("\r", "\n", "\x00")
            ):
                raise ValueError("Email configuration contains invalid control characters.")

        # Brevo HTTP API fails closed when any required setting is missing or unsafe.
        if self.email_adapter == "brevo":
            missing: list[str] = []
            from_addr = (self.email_from_address or "").strip()
            api_url = self.brevo_api_url.strip()
            raw_key = (
                self.brevo_api_key.get_secret_value() if self.brevo_api_key is not None else ""
            )
            cleaned_key = raw_key.strip()

            if not from_addr or "@" not in from_addr:
                missing.append("MMM_EMAIL_FROM_ADDRESS")
            if not cleaned_key:
                missing.append("MMM_BREVO_API_KEY")
            if not api_url:
                missing.append("MMM_BREVO_API_URL")
            if missing:
                raise ValueError(
                    f"Brevo email adapter configuration is incomplete: {', '.join(missing)}"
                )
            if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in cleaned_key):
                raise ValueError("MMM_BREVO_API_KEY must not contain whitespace or control chars.")
            if any(
                ch in value
                for value in (from_addr, self.email_from_name, api_url)
                for ch in ("\r", "\n", "\x00")
            ):
                raise ValueError("Email configuration contains invalid control characters.")
            parsed_url = urlsplit(api_url)
            if parsed_url.scheme != "https" or not parsed_url.hostname:
                raise ValueError("MMM_BREVO_API_URL must use https:// with an explicit host.")
            if parsed_url.username or parsed_url.password:
                raise ValueError("MMM_BREVO_API_URL must not contain credentials.")
            if parsed_url.query or parsed_url.fragment:
                raise ValueError("MMM_BREVO_API_URL must not contain a query or fragment.")

        # Staging and production must always enforce HTTPS-only cookies and OTP HMAC key.
        if self.app_env in {"staging", "production"}:
            if self.cookie_secure is False:
                raise ValueError("MMM_COOKIE_SECURE cannot be false in staging or production")
            if not self.web_origin.startswith("https://"):
                raise ValueError("MMM_WEB_ORIGIN must use https:// in staging or production")
            if self.otp_hmac_key is None or len(self.otp_hmac_key.get_secret_value().strip()) < 32:
                raise ValueError(
                    "MMM_OTP_HMAC_KEY must be set to at least 32 characters in staging/production"
                )
        elif self.otp_hmac_key is not None and self.otp_hmac_key.get_secret_value():
            if len(self.otp_hmac_key.get_secret_value().strip()) < 32:
                raise ValueError("MMM_OTP_HMAC_KEY must be at least 32 characters when provided")

        return self

    @property
    def effective_cookie_secure(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.app_env in {"staging", "production"}

    @property
    def session_cookie_name(self) -> str:
        return "__Host-mmm_session" if self.effective_cookie_secure else "mmm_session"

    @property
    def csrf_cookie_name(self) -> str:
        return "__Host-mmm_csrf" if self.effective_cookie_secure else "mmm_csrf"

    @property
    def parsed_trusted_proxy_ips(self) -> frozenset[str]:
        return frozenset(ip for ip in self.trusted_proxy_ips.split(",") if ip)

    @property
    def database_configured(self) -> bool:
        return bool(self.db_user and self.db_password and self.db_password.get_secret_value())

    @property
    def database_url(self) -> URL | None:
        if not self.database_configured:
            return None
        assert self.db_password is not None
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.db_user,
            password=self.db_password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
