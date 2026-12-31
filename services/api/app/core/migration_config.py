"""Alembic-only database configuration using the dedicated migrator role."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

_API_DIR = Path(__file__).resolve().parents[2]
_REPOSITORY_ROOT = _API_DIR.parents[1]
_ENV_FILES = (_REPOSITORY_ROOT / ".env", _API_DIR / ".env")

_DISALLOWED_MIGRATION_USERS = frozenset(
    {
        "postgres",
        "mmm_app",
        "mmm_auth_app",
        "mmm_schema_owner",
        "mmm_operation_executor",
        "mmm_auth_executor",
        "mmm_history_writer",
    }
)


class MigrationSettings(BaseSettings):
    """Credentials and connection details for Alembic only."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        env_prefix="MMM_MIGRATION_",
        extra="ignore",
    )

    db_host: str = "127.0.0.1"
    db_port: int = Field(default=5434, ge=1, le=65535)
    db_name: str = "make_my_marriage_dev"
    db_user: str | None = None
    db_password: SecretStr | None = None

    @field_validator("db_user")
    @classmethod
    def validate_db_user(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if normalized.lower() in _DISALLOWED_MIGRATION_USERS:
            raise ValueError(
                f"MMM_MIGRATION_DB_USER cannot use role {normalized!r}; use mmm_migrator"
            )
        return normalized or None

    def require_database_url(self) -> URL:
        missing: list[str] = []
        if not self.db_user:
            missing.append("MMM_MIGRATION_DB_USER")
        if self.db_password is None or not self.db_password.get_secret_value():
            missing.append("MMM_MIGRATION_DB_PASSWORD")
        if missing:
            names = ", ".join(missing)
            raise RuntimeError(f"Alembic migration configuration is missing: {names}")

        assert self.db_user is not None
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
def get_migration_settings() -> MigrationSettings:
    return MigrationSettings()
