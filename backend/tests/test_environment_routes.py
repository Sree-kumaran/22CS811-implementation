"""Route-level tests for provider status, OpenAQ locations, weather, and snapshot endpoints."""

from fastapi.testclient import TestClient
import httpx

from app.api.dependencies import get_nasa_power_client, get_openaq_client
from app.core.config import load_settings
from app.main import create_app
from app.providers.nasa_power import NasaPowerClient
from app.providers.openaq import OpenAQClient

DUMMY_KEY = "route-test-dummy-key-abc"


def _build_app(openaq_key: str | None = DUMMY_KEY):
    settings = load_settings(_env_file=None, app_env="test", openaq_api_key=openaq_key)
    return settings, create_app(settings=settings)


def test_providers_status_reports_configuration_without_exposing_key() -> None:
    _settings, app = _build_app(openaq_key=DUMMY_KEY)
    with TestClient(app) as client:
        response = client.get("/api/providers/status")

    assert response.status_code == 200
    assert DUMMY_KEY not in response.text
    providers = response.json()["providers"]
    assert providers["openaq"]["state"] == "configured"
    assert providers["nasa_power"]["state"] == "configured"
    assert providers["nasa_power"]["requires_api_key"] is False
    assert providers["openweather"]["state"] == "deferred"
    assert providers["groq"]["state"] == "deferred"


def test_locations_search_missing_key_returns_503_error_envelope() -> None:
    _settings, app = _build_app(openaq_key=None)
    with TestClient(app) as client:
        response = client.get("/api/locations/search?iso=IN")

    assert response.status_code == 503
    body = response.json()
    assert body["error"] == "ProviderConfigError"
    assert body["provider"] == "openaq"
    assert "OPENAQ_API_KEY" in body["message"]


def test_locations_search_requires_coordinate_pair() -> None:
    _settings, app = _build_app()
    with TestClient(app) as client:
        response = client.get("/api/locations/search?latitude=13.0")

    assert response.status_code == 400
    assert response.json()["provider"] == "openaq"


def test_environment_weather_validation_and_success() -> None:
    settings, app = _build_app()

    def nasa_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "header": {"title": "NASA POWER Test", "fill_value": -999.0},
                "parameters": {"T2M": {"units": "C", "longname": "Temp 2m"}},
                "features": [
                    {
                        "geometry": {"type": "Point", "coordinates": [79.0, 12.0]},
                        "properties": {"parameter": {"T2M": {"20250101": 27.5, "20250102": -999.0}}},
                    }
                ],
            },
        )

    app.dependency_overrides[get_nasa_power_client] = lambda: NasaPowerClient(
        settings=settings,
        http_client=httpx.Client(transport=httpx.MockTransport(nasa_handler)),
    )

    with TestClient(app) as client:
        # Invalid narrow bounding box (< 2 degrees)
        bad = client.get(
            "/api/environment/weather",
            params={
                "start_date": "2025-01-01",
                "end_date": "2025-01-02",
                "lat_min": 12.0,
                "lat_max": 12.5,
                "lon_min": 79.0,
                "lon_max": 81.0,
            },
        )
        assert bad.status_code == 400

        ok = client.get(
            "/api/environment/weather",
            params={
                "start_date": "2025-01-01",
                "end_date": "2025-01-02",
                "lat_min": 11.0,
                "lat_max": 14.0,
                "lon_min": 78.0,
                "lon_max": 81.0,
                "parameters": "T2M",
            },
        )

    assert ok.status_code == 200
    payload = ok.json()
    assert payload["source"] == "NASA POWER"
    assert payload["spatial_representation"] == "gridded_regional"
    assert payload["daily_summary"][0]["mean"] == 27.5
    assert payload["daily_summary"][1]["mean"] is None
    assert payload["daily_summary"][1]["missing_points"] == 1


def test_environment_snapshot_keeps_sources_separate_and_handles_partial_failure() -> None:
    settings, app = _build_app()

    def openaq_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/locations/2178"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": 2178,
                            "name": "Velachery",
                            "coordinates": {"latitude": 12.99, "longitude": 80.22},
                            "sensors": [
                                {
                                    "id": 5001,
                                    "parameter": {
                                        "name": "pm25",
                                        "displayName": "PM2.5",
                                        "units": "µg/m³",
                                    },
                                }
                            ],
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "sensorsId": 5001,
                        "value": 41.2,
                        "datetime": {"utc": "2025-01-01T08:00:00Z"},
                    }
                ]
            },
        )

    def nasa_fail_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    app.dependency_overrides[get_openaq_client] = lambda: OpenAQClient(
        settings=settings,
        http_client=httpx.Client(transport=httpx.MockTransport(openaq_handler)),
    )
    app.dependency_overrides[get_nasa_power_client] = lambda: NasaPowerClient(
        settings=settings,
        http_client=httpx.Client(transport=httpx.MockTransport(nasa_fail_handler)),
    )

    with TestClient(app) as client:
        response = client.get(
            "/api/environment/snapshot",
            params={
                "location_id": 2178,
                "start_date": "2025-01-01",
                "end_date": "2025-01-02",
            },
        )

    assert response.status_code == 200
    data = response.json()
    assert data["air_quality_status"]["status"] == "ok"
    assert data["air_quality"]["observations"][0]["value"] == 41.2
    assert data["meteorology_status"]["status"] == "error"
    assert data["meteorology"] is None
    assert "kept separate" in data["alignment_note"].lower()
