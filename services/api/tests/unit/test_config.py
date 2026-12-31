from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.auth_config import AuthSettings
from app.core.config import Settings
from app.core.migration_config import MigrationSettings


def test_default_database_port_and_missing_runtime_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MMM_DB_HOST", raising=False)
    monkeypatch.delenv("MMM_DB_PASSWORD", raising=False)
    monkeypatch.delenv("MMM_DB_PORT", raising=False)
    settings = Settings(_env_file=None, db_password=None)
    assert settings.db_host == "127.0.0.1"
    assert settings.db_port == 5434
    assert settings.db_name == "make_my_marriage_dev"
    assert settings.db_user == "mmm_app"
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
    assert "runtime-secret" not in repr(settings)


def test_database_url_escapes_password_characters() -> None:
    settings = Settings(_env_file=None, db_password="p@ss:/%?#")

    assert settings.database_url is not None
    rendered = settings.database_url.render_as_string(hide_password=False)
    assert "p%40ss%3A%2F%25%3F%23" in rendered
    assert "p@ss:/%?#" not in rendered


def test_invalid_database_port_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, db_port=70000)


def test_runtime_settings_ignore_auth_and_migration_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MMM_DB_USER", "mmm_app")
    monkeypatch.setenv("MMM_DB_PASSWORD", "runtime-password")
    monkeypatch.setenv("MMM_AUTH_DB_USER", "mmm_auth_app")
    monkeypatch.setenv("MMM_AUTH_DB_PASSWORD", "auth-password")
    monkeypatch.setenv("MMM_MIGRATION_DB_USER", "mmm_migrator")
    monkeypatch.setenv("MMM_MIGRATION_DB_PASSWORD", "migration-password")

    settings = Settings(_env_file=None)

    assert settings.database_url is not None
    assert settings.database_url.username == "mmm_app"
    assert settings.database_url.password == "runtime-password"


def test_auth_settings_defaults_and_missing_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MMM_AUTH_DB_HOST", raising=False)
    monkeypatch.delenv("MMM_AUTH_DB_PASSWORD", raising=False)
    monkeypatch.delenv("MMM_AUTH_DB_PORT", raising=False)
    monkeypatch.delenv("MMM_AUTH_DB_USER", raising=False)

    settings = AuthSettings(_env_file=None, db_password=None)

    assert settings.db_host == "127.0.0.1"
    assert settings.db_port == 5434
    assert settings.db_name == "make_my_marriage_dev"
    assert settings.db_user == "mmm_auth_app"
    assert settings.database_configured is False
    assert settings.database_url is None


def test_auth_settings_do_not_fall_back_to_runtime_or_migration_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MMM_DB_USER", "mmm_app")
    monkeypatch.setenv("MMM_DB_PASSWORD", "runtime-password")
    monkeypatch.setenv("MMM_MIGRATION_DB_USER", "mmm_migrator")
    monkeypatch.setenv("MMM_MIGRATION_DB_PASSWORD", "migration-password")
    monkeypatch.delenv("MMM_AUTH_DB_USER", raising=False)
    monkeypatch.delenv("MMM_AUTH_DB_PASSWORD", raising=False)

    settings = AuthSettings(_env_file=None)

    assert settings.database_configured is False
    assert settings.database_url is None
    with pytest.raises(RuntimeError, match="MMM_AUTH_DB_PASSWORD") as exc_info:
        settings.require_database_url()
    assert "runtime-password" not in str(exc_info.value)
    assert "migration-password" not in str(exc_info.value)


def test_auth_settings_escape_and_mask_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MMM_AUTH_DB_USER", "mmm_auth_app")
    monkeypatch.setenv("MMM_AUTH_DB_PASSWORD", "auth@sec:/%?#")
    monkeypatch.setenv("MMM_AUTH_DB_PORT", "5546")

    settings = AuthSettings(_env_file=None)

    assert settings.database_configured is True
    assert "auth@sec:/%?#" not in str(settings.db_password)
    assert "auth@sec:/%?#" not in repr(settings)
    url = settings.require_database_url()
    rendered = url.render_as_string(hide_password=False)
    assert url.username == "mmm_auth_app"
    assert url.port == 5546
    assert "auth%40sec%3A%2F%25%3F%23" in rendered


def test_auth_settings_reject_invalid_port() -> None:
    with pytest.raises(ValidationError):
        AuthSettings(_env_file=None, db_port=0)


@pytest.mark.parametrize(
    "forbidden_role",
    [
        "postgres",
        "mmm_migrator",
        "mmm_auth_app",
        "mmm_schema_owner",
        "mmm_operation_executor",
        "mmm_auth_executor",
        "mmm_history_writer",
    ],
)
def test_runtime_settings_reject_disallowed_roles(forbidden_role: str) -> None:
    with pytest.raises(ValidationError, match="MMM_DB_USER cannot use role"):
        Settings(_env_file=None, db_user=forbidden_role)


@pytest.mark.parametrize(
    "forbidden_role",
    [
        "postgres",
        "mmm_migrator",
        "mmm_app",
        "mmm_schema_owner",
        "mmm_operation_executor",
        "mmm_auth_executor",
        "mmm_history_writer",
    ],
)
def test_auth_settings_reject_disallowed_roles(forbidden_role: str) -> None:
    with pytest.raises(ValidationError, match="MMM_AUTH_DB_USER cannot use role"):
        AuthSettings(_env_file=None, db_user=forbidden_role)


@pytest.mark.parametrize(
    "forbidden_role",
    [
        "postgres",
        "mmm_app",
        "mmm_auth_app",
        "mmm_schema_owner",
        "mmm_operation_executor",
        "mmm_auth_executor",
        "mmm_history_writer",
    ],
)
def test_migration_settings_reject_disallowed_roles(forbidden_role: str) -> None:
    with pytest.raises(ValidationError, match="MMM_MIGRATION_DB_USER cannot use role"):
        MigrationSettings(_env_file=None, db_user=forbidden_role)


def test_migration_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MMM_MIGRATION_DB_HOST", raising=False)
    monkeypatch.delenv("MMM_MIGRATION_DB_PORT", raising=False)
    monkeypatch.delenv("MMM_MIGRATION_DB_NAME", raising=False)
    monkeypatch.delenv("MMM_MIGRATION_DB_USER", raising=False)
    monkeypatch.delenv("MMM_MIGRATION_DB_PASSWORD", raising=False)

    settings = MigrationSettings(_env_file=None)

    assert settings.db_host == "127.0.0.1"
    assert settings.db_port == 5434
    assert settings.db_name == "make_my_marriage_dev"
    assert settings.db_user is None
    assert settings.db_password is None


def test_migration_settings_do_not_fall_back_to_runtime_or_auth_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MMM_DB_USER", "mmm_app")
    monkeypatch.setenv("MMM_DB_PASSWORD", "runtime-password")
    monkeypatch.setenv("MMM_AUTH_DB_USER", "mmm_auth_app")
    monkeypatch.setenv("MMM_AUTH_DB_PASSWORD", "auth-password")
    monkeypatch.delenv("MMM_MIGRATION_DB_USER", raising=False)
    monkeypatch.delenv("MMM_MIGRATION_DB_PASSWORD", raising=False)

    settings = MigrationSettings(_env_file=None)

    with pytest.raises(RuntimeError, match="MMM_MIGRATION_DB_USER.*MMM_MIGRATION_DB_PASSWORD"):
        settings.require_database_url()


def test_migration_settings_use_only_migrator_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MMM_DB_USER", "mmm_app")
    monkeypatch.setenv("MMM_DB_PASSWORD", "runtime-password")
    monkeypatch.setenv("MMM_AUTH_DB_USER", "mmm_auth_app")
    monkeypatch.setenv("MMM_AUTH_DB_PASSWORD", "auth-password")
    monkeypatch.setenv("MMM_MIGRATION_DB_USER", "mmm_migrator")
    monkeypatch.setenv("MMM_MIGRATION_DB_PASSWORD", "migrator-password")
    monkeypatch.setenv("MMM_MIGRATION_DB_PORT", "5545")

    url = MigrationSettings(_env_file=None).require_database_url()

    assert url.username == "mmm_migrator"
    assert url.password == "migrator-password"
    assert url.port == 5545


def test_env_file_precedence_root_then_api_then_process(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root_env = tmp_path / "root.env"
    api_env = tmp_path / "api.env"
    root_env.write_text(
        "MMM_DB_HOST=root-host\nMMM_DB_PORT=5434\nMMM_AUTH_DB_HOST=root-auth-host\n",
        encoding="utf-8",
    )
    api_env.write_text(
        "MMM_DB_HOST=api-host\nMMM_AUTH_DB_HOST=api-auth-host\nMMM_AUTH_DB_PASSWORD=from-file\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("MMM_DB_HOST", raising=False)
    monkeypatch.delenv("MMM_DB_PORT", raising=False)
    monkeypatch.setenv("MMM_AUTH_DB_HOST", "process-auth-host")

    runtime = Settings(_env_file=(root_env, api_env))
    auth = AuthSettings(_env_file=(root_env, api_env))

    assert runtime.db_host == "api-host"
    assert runtime.db_port == 5434
    assert auth.db_host == "process-auth-host"
    assert auth.database_configured is True
