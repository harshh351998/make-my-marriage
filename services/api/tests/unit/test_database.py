from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.core.auth_config import AuthSettings
from app.core.config import Settings
from app.core.database import create_auth_engine, create_runtime_engine, get_auth_db_session
from app.main import create_app


def test_application_creates_and_disposes_separate_runtime_and_auth_engines() -> None:
    runtime_engine = create_engine("sqlite+pysqlite:///:memory:")
    auth_engine = create_engine("sqlite+pysqlite:///:memory:")
    runtime_engine.dispose = Mock(wraps=runtime_engine.dispose)  # type: ignore[method-assign]
    auth_engine.dispose = Mock(wraps=auth_engine.dispose)  # type: ignore[method-assign]
    runtime_factory = Mock(return_value=runtime_engine)
    auth_factory = Mock(return_value=auth_engine)
    app = create_app(
        settings_provider=lambda: Settings(_env_file=None),
        engine_factory=runtime_factory,
        auth_settings_provider=lambda: AuthSettings(_env_file=None),
        auth_engine_factory=auth_factory,
    )

    with TestClient(app):
        assert app.state.db_engine is runtime_engine
        assert app.state.auth_db_engine is auth_engine
        assert app.state.db_engine is not app.state.auth_db_engine

    runtime_factory.assert_called_once()
    auth_factory.assert_called_once()
    runtime_engine.dispose.assert_called_once()
    auth_engine.dispose.assert_called_once()


def test_runtime_engine_is_disposed_even_if_auth_engine_creation_fails() -> None:
    runtime_engine = create_engine("sqlite+pysqlite:///:memory:")
    runtime_engine.dispose = Mock(wraps=runtime_engine.dispose)  # type: ignore[method-assign]
    app = create_app(
        settings_provider=lambda: Settings(_env_file=None),
        engine_factory=Mock(return_value=runtime_engine),
        auth_settings_provider=lambda: AuthSettings(_env_file=None),
        auth_engine_factory=Mock(side_effect=RuntimeError("auth pool init failed")),
    )

    with pytest.raises(RuntimeError, match="auth pool init failed"):
        with TestClient(app):
            pass

    runtime_engine.dispose.assert_called_once()


def test_runtime_and_auth_engines_set_distinct_application_names() -> None:
    runtime_settings = Settings(_env_file=None, db_user="mmm_app", db_password="rt-password")
    auth_settings = AuthSettings(_env_file=None, db_user="mmm_auth_app", db_password="au-password")

    with patch("app.core.database.create_engine") as mock_create:
        create_runtime_engine(runtime_settings)
        create_auth_engine(auth_settings)

    assert mock_create.call_count == 2
    runtime_call, auth_call = mock_create.call_args_list
    assert runtime_call.args[0].username == "mmm_app"
    assert runtime_call.kwargs["connect_args"]["application_name"] == "mmm_app"
    assert auth_call.args[0].username == "mmm_auth_app"
    assert auth_call.kwargs["connect_args"]["application_name"] == "mmm_auth_app"


def test_get_auth_db_session_raises_when_unconfigured() -> None:
    request = Mock()
    request.app.state.auth_session_factory = None

    with pytest.raises(RuntimeError, match="Authentication database is not configured"):
        next(get_auth_db_session(request))
