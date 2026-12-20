"""Shared pytest fixtures for backend tests."""

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, load_settings
from app.main import create_app


@pytest.fixture
def test_settings() -> Settings:
    """Return isolated test settings independent of any local .env file."""
    return load_settings(
        _env_file=None,
        app_env="test",
        log_level="WARNING",
        mongodb_uri="mongodb://localhost:27017",
        mongodb_db_name="air_quality_test",
        cors_origins=["http://localhost:5173"],
        openaq_api_key=None,
        openweather_api_key=None,
        groq_api_key=None,
    )


@pytest.fixture
def client(test_settings: Settings) -> TestClient:
    """Return a FastAPI TestClient configured with isolated test settings."""
    application = create_app(settings=test_settings)
    with TestClient(application) as test_client:
        yield test_client
