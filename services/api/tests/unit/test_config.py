import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.migration_config import MigrationSettings


def test_default_database_port_and_missing_runtime_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MMM_DB_PASSWORD", raising=False)
    monkeypatch.delenv("MMM_DB_PORT", raising=False)
    settings = Settings(_env_file=None, db_password=None)
    assert settings.db_port == 5434
    assert settings.database_configured is False
    assert settings.database_url is None


def test_environment_variable_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MMM_DB_USER", "runtime-user")
    monkeypatch.setenv("MMM_DB_PASSWORD", "runtime-secret")
    monkeypatch.setenv("MMM_DB_PORT", "5544")

    settings = Settings(_env_file=None)

    assert settings.db_user == "runtime-user"
    assert settings.db_port == 5544
    assert settings.database_configured
    assert "runtime-secret" not in str(settings.db_password)


def test_database_url_escapes_password_characters() -> None:
    settings = Settings(_env_file=None, db_password="p@ss:/%?#")

    assert settings.database_url is not None
    rendered = settings.database_url.render_as_string(hide_password=False)
    assert "p%40ss%3A%2F%25%3F%23" in rendered
    assert "p@ss:/%?#" not in rendered


def test_invalid_database_port_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, db_port=70000)


def test_runtime_settings_ignore_migration_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MMM_DB_USER", "mmm_app")
    monkeypatch.setenv("MMM_DB_PASSWORD", "runtime-password")
    monkeypatch.setenv("MMM_MIGRATION_DB_USER", "mmm_migrator")
    monkeypatch.setenv("MMM_MIGRATION_DB_PASSWORD", "migration-password")

    settings = Settings(_env_file=None)

    assert settings.database_url is not None
    assert settings.database_url.username == "mmm_app"
    assert settings.database_url.password == "runtime-password"


def test_migration_settings_do_not_fall_back_to_runtime_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MMM_DB_USER", "mmm_app")
    monkeypatch.setenv("MMM_DB_PASSWORD", "runtime-password")
    monkeypatch.delenv("MMM_MIGRATION_DB_USER", raising=False)
    monkeypatch.delenv("MMM_MIGRATION_DB_PASSWORD", raising=False)

    settings = MigrationSettings(_env_file=None)

    with pytest.raises(RuntimeError, match="MMM_MIGRATION_DB_USER.*MMM_MIGRATION_DB_PASSWORD"):
        settings.require_database_url()


def test_migration_settings_use_only_migrator_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MMM_DB_USER", "mmm_app")
    monkeypatch.setenv("MMM_DB_PASSWORD", "runtime-password")
    monkeypatch.setenv("MMM_MIGRATION_DB_USER", "mmm_migrator")
    monkeypatch.setenv("MMM_MIGRATION_DB_PASSWORD", "migrator-password")
    monkeypatch.setenv("MMM_MIGRATION_DB_PORT", "5545")

    url = MigrationSettings(_env_file=None).require_database_url()

    assert url.username == "mmm_migrator"
    assert url.password == "migrator-password"
    assert url.port == 5545
