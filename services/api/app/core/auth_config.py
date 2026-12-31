"""Authentication runtime database configuration using mmm_auth_app only."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

_API_DIR = Path(__file__).resolve().parents[2]
_REPOSITORY_ROOT = _API_DIR.parents[1]
_ENV_FILES = (_REPOSITORY_ROOT / ".env", _API_DIR / ".env")

_DISALLOWED_AUTH_USERS = frozenset(
    {
        "postgres",
        "mmm_migrator",
        "mmm_app",
        "mmm_schema_owner",
        "mmm_operation_executor",
        "mmm_auth_executor",
        "mmm_history_writer",
    }
)


class AuthSettings(BaseSettings):
    """Settings for the dedicated authentication database role only.

    Note: Separate settings and connection pools provide database credential
    separation only, not OS process isolation (see UDR-003).
    """

    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        env_prefix="MMM_AUTH_",
        extra="ignore",
    )

    db_host: str = "127.0.0.1"
    db_port: int = Field(default=5434, ge=1, le=65535)
    db_name: str = "make_my_marriage_dev"
    db_user: str = "mmm_auth_app"
    db_password: SecretStr | None = None

    @field_validator("db_user")
    @classmethod
    def validate_db_user(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("MMM_AUTH_DB_USER must not be empty")
        if normalized.lower() in _DISALLOWED_AUTH_USERS:
            raise ValueError(f"MMM_AUTH_DB_USER cannot use role {normalized!r}; use mmm_auth_app")
        return normalized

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

    def require_database_url(self) -> URL:
        missing: list[str] = []
        if not self.db_user:
            missing.append("MMM_AUTH_DB_USER")
        if self.db_password is None or not self.db_password.get_secret_value():
            missing.append("MMM_AUTH_DB_PASSWORD")
        if missing:
            names = ", ".join(missing)
            raise RuntimeError(f"Authentication database configuration is missing: {names}")
        url = self.database_url
        assert url is not None
        return url


@lru_cache
def get_auth_settings() -> AuthSettings:
    return AuthSettings()
