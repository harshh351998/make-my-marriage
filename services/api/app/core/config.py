"""Runtime application configuration."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

_API_DIR = Path(__file__).resolve().parents[2]
_REPOSITORY_ROOT = _API_DIR.parents[1]
_ENV_FILES = (_REPOSITORY_ROOT / ".env", _API_DIR / ".env")


class Settings(BaseSettings):
    """Settings for FastAPI and its normal runtime database role only."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        env_prefix="MMM_",
        extra="ignore",
    )

    app_env: str = "development"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    db_host: str = "localhost"
    db_port: int = Field(default=5434, ge=1, le=65535)
    db_name: str = "make_my_marriage_dev"
    db_user: str = "mmm_app"
    db_password: SecretStr | None = None
    web_origin: str = "http://localhost:3000"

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
