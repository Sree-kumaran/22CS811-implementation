"""Tests for the GET /api/health endpoint."""

from datetime import datetime

from fastapi.testclient import TestClient

from app.core.config import load_settings
from app.main import create_app


def test_health_endpoint_returns_structured_ok_payload(client: TestClient) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    payload = response.json()

    assert payload["status"] == "ok"
    assert (
        payload["service"]
        == "Real-Time Air Quality Forecasting and Pollution Hotspot Prediction"
    )
    assert payload["version"] == "0.1.0"
    assert payload["environment"] == "test"

    # Timestamp must parse as a valid timezone-aware ISO-8601 timestamp.
    parsed_ts = datetime.fromisoformat(payload["timestamp"])
    assert parsed_ts.tzinfo is not None

    assert payload["database"]["state"] == "not_integrated"
    assert "air_quality_test" in payload["database"]["detail"]

    providers = payload["external_providers"]
    assert providers["openaq"]["state"] == "not_configured"
    assert providers["openweather"]["state"] == "not_configured"
    assert providers["groq"]["state"] == "not_configured"


def test_health_endpoint_reports_configured_providers_without_exposing_secrets() -> None:
    sentinel = "unit-test-sentinel-key"
    settings = load_settings(
        _env_file=None,
        app_env="test",
        openaq_api_key=sentinel,
        openweather_api_key=None,
        groq_api_key=sentinel,
    )
    app = create_app(settings=settings)
    with TestClient(app) as test_client:
        response = test_client.get("/api/health")

    assert response.status_code == 200
    body_text = response.text
    assert sentinel not in body_text

    providers = response.json()["external_providers"]
    assert providers["openaq"]["state"] == "configured"
    assert providers["openweather"]["state"] == "not_configured"
    assert providers["groq"]["state"] == "configured"


def test_health_endpoint_allows_configured_cors_origin(client: TestClient) -> None:
    response = client.get(
        "/api/health",
        headers={"Origin": "http://localhost:5173"},
    )

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"
