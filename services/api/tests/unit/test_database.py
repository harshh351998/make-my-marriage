from unittest.mock import Mock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.core.config import Settings
from app.main import create_app


def test_application_disposes_its_single_engine_on_shutdown() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    engine.dispose = Mock(wraps=engine.dispose)  # type: ignore[method-assign]
    engine_factory = Mock(return_value=engine)
    app = create_app(
        settings_provider=lambda: Settings(_env_file=None),
        engine_factory=engine_factory,
    )

    with TestClient(app):
        assert app.state.db_engine is engine

    engine_factory.assert_called_once()
    engine.dispose.assert_called_once()
