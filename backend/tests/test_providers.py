"""Unit tests for OpenAQ v3 and NASA POWER providers using mocked HTTP transport."""

from datetime import date
import logging

import httpx
import pytest

from app.core.config import load_settings
from app.providers.exceptions import (
    ProviderConfigError,
    ProviderNotFoundError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUpstreamError,
    ProviderValidationError,
)
from app.providers.nasa_power import NasaPowerClient, validate_nasa_power_params
from app.providers.openaq import OpenAQClient

TEST_OPENAQ_KEY = "mock-openaq-key-not-real-12345"


def _make_settings(*, openaq_key: str | None = TEST_OPENAQ_KEY):
    return load_settings(
        _env_file=None,
        app_env="test",
        openaq_api_key=openaq_key,
    )


def _sample_location_payload():
    return {
        "results": [
            {
                "id": 2178,
                "name": "Velachery Res. Area, Chennai - CPCB",
                "locality": "Chennai",
                "timezone": "Asia/Kolkata",
                "country": {"code": "IN", "name": "India"},
                "coordinates": {"latitude": 12.9903, "longitude": 80.2185},
                "provider": {"name": "CPCB"},
                "datetimeFirst": {"utc": "2020-01-01T00:00:00Z"},
                "datetimeLast": {"utc": "2026-12-20T05:00:00Z"},
                "sensors": [
                    {
                        "id": 5001,
                        "parameter": {
                            "name": "pm25",
                            "displayName": "PM2.5",
                            "units": "µg/m³",
                        },
                    },
                    {
                        "id": 5002,
                        "parameter": {
                            "name": "no2",
                            "displayName": "NO2",
                            "units": "µg/m³",
                        },
                    },
                ],
            },
            {
                "id": 9999,
                "name": "ITO, Delhi - CPCB",
                "locality": "Delhi",
                "country": {"code": "IN", "name": "India"},
                "coordinates": {"latitude": 28.6286, "longitude": 77.2411},
                "sensors": [],
            },
        ]
    }


def test_openaq_missing_key_raises_config_error_without_http_call() -> None:
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    client = OpenAQClient(
        settings=_make_settings(openaq_key=None),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(ProviderConfigError) as exc_info:
        client.search_locations(iso="IN")

    assert called is False
    assert "OPENAQ_API_KEY" in exc_info.value.message


def test_openaq_sends_x_api_key_without_logging_secret(caplog) -> None:
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(200, json=_sample_location_payload())

    client = OpenAQClient(
        settings=_make_settings(),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with caplog.at_level(logging.INFO):
        results = client.search_locations(iso="IN", query="chennai")

    assert captured_headers.get("x-api-key") == TEST_OPENAQ_KEY
    assert len(results) == 1
    assert results[0].location_id == 2178
    assert results[0].parameters == ["pm25", "no2"]
    assert TEST_OPENAQ_KEY not in caplog.text


def test_openaq_observations_join_sensors_and_preserve_metadata() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/locations/2178"):
            return httpx.Response(
                200, json={"results": [_sample_location_payload()["results"][0]]}
            )
        if request.url.path.endswith("/locations/2178/latest"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "sensorsId": 5001,
                            "value": 38.4,
                            "datetime": {
                                "utc": "2026-12-20T05:00:00Z",
                                "local": "2026-12-20T10:30:00+05:30",
                            },
                            "coordinates": {"latitude": 12.9903, "longitude": 80.2185},
                        }
                    ]
                },
            )
        return httpx.Response(404)

    client = OpenAQClient(
        settings=_make_settings(),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    location, observations = client.get_location_observations(2178)

    assert location.location_id == 2178
    assert len(observations) == 1
    obs = observations[0]
    assert obs.parameter == "pm25"
    assert obs.display_name == "PM2.5"
    assert obs.value == 38.4
    assert obs.unit == "µg/m³"
    assert obs.observed_at_utc == "2026-12-20T05:00:00Z"
    assert obs.observed_at_local == "2026-12-20T10:30:00+05:30"
    assert obs.source == "OpenAQ API v3"
    assert obs.data_type == "station_observation"


@pytest.mark.parametrize(
    ("status_code", "expected_exc"),
    [
        (401, ProviderUpstreamError),
        (404, ProviderNotFoundError),
        (429, ProviderRateLimitError),
        (500, ProviderUpstreamError),
    ],
)
def test_openaq_maps_http_error_statuses(status_code: int, expected_exc) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"detail": "error"})

    client = OpenAQClient(
        settings=_make_settings(),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(expected_exc) as exc_info:
        client.search_locations()

    assert TEST_OPENAQ_KEY not in exc_info.value.message


def test_openaq_handles_timeout_and_malformed_json() -> None:
    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    timeout_client = OpenAQClient(
        settings=_make_settings(),
        http_client=httpx.Client(transport=httpx.MockTransport(timeout_handler)),
    )
    with pytest.raises(ProviderTimeoutError):
        timeout_client.search_locations()

    def bad_json_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"{not-valid-json")

    bad_json_client = OpenAQClient(
        settings=_make_settings(),
        http_client=httpx.Client(transport=httpx.MockTransport(bad_json_handler)),
    )
    with pytest.raises(ProviderUpstreamError, match="malformed JSON"):
        bad_json_client.search_locations()


def test_nasa_power_validates_dates_bounds_and_parameters() -> None:
    # Start after end
    with pytest.raises(ProviderValidationError, match="start_date"):
        validate_nasa_power_params(
            start_date=date(2025, 1, 10),
            end_date=date(2025, 1, 5),
            lat_min=11,
            lat_max=14,
            lon_min=78,
            lon_max=81,
            parameters=["T2M"],
        )

    # Bounding box narrower than 2 degrees
    with pytest.raises(ProviderValidationError, match="2°"):
        validate_nasa_power_params(
            start_date=date(2025, 1, 1),
            end_date=date(2025, 1, 3),
            lat_min=12.0,
            lat_max=13.0,
            lon_min=78.0,
            lon_max=81.0,
            parameters=["T2M"],
        )

    # Unsupported parameter
    with pytest.raises(ProviderValidationError, match="Unsupported"):
        validate_nasa_power_params(
            start_date=date(2025, 1, 1),
            end_date=date(2025, 1, 3),
            lat_min=11.0,
            lat_max=14.0,
            lon_min=78.0,
            lon_max=81.0,
            parameters=["NOT_A_PARAM"],
        )


def test_nasa_power_parses_regional_geojson_and_excludes_minus_999_sentinel() -> None:
    captured_headers: dict[str, str] = {}
    captured_params: dict[str, str] = {}

    sample_payload = {
        "type": "FeatureCollection",
        "header": {
            "title": "NASA/POWER Daily Regional Data",
            "fill_value": -999.0,
        },
        "parameters": {
            "T2M": {"units": "C", "longname": "Temperature at 2 Meters"},
        },
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [78.0, 11.0]},
                "properties": {
                    "parameter": {
                        "T2M": {"20250101": 24.0, "20250102": -999.0},
                    }
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [79.0, 12.0]},
                "properties": {
                    "parameter": {
                        "T2M": {"20250101": 26.0, "20250102": -999.0},
                    }
                },
            },
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        captured_params.update(dict(request.url.params))
        return httpx.Response(200, json=sample_payload)

    client = NasaPowerClient(
        settings=_make_settings(),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    result = client.fetch_regional_daily(
        start_date=date(2025, 1, 1),
        end_date=date(2025, 1, 2),
        lat_min=11.0,
        lat_max=14.0,
        lon_min=78.0,
        lon_max=81.0,
        parameters=["T2M"],
    )

    # Never send an API key to NASA POWER
    assert "x-api-key" not in captured_headers
    assert "authorization" not in captured_headers
    assert captured_params["start"] == "20250101"
    assert captured_params["end"] == "20250102"
    assert captured_params["community"] == "RE"
    assert captured_params["format"] == "JSON"

    assert result.grid_points_count == 2
    assert result.spatial_representation == "gridded_regional"
    assert result.temporal_resolution == "daily"
    assert "not live ground-station" in result.disclaimer.lower()

    # Check individual records converted -999 to None / is_missing=True
    day2_records = [rec for rec in result.records if rec.date == "2025-01-02"]
    assert len(day2_records) == 2
    assert all(rec.value is None and rec.is_missing is True for rec in day2_records)

    # Check daily summary statistics exclude -999 completely
    summary_by_date = {item.date: item for item in result.daily_summary}
    assert summary_by_date["2025-01-01"].mean == 25.0
    assert summary_by_date["2025-01-01"].min_value == 24.0
    assert summary_by_date["2025-01-01"].max_value == 26.0
    assert summary_by_date["2025-01-01"].valid_points == 2
    assert summary_by_date["2025-01-01"].missing_points == 0

    assert summary_by_date["2025-01-02"].mean is None
    assert summary_by_date["2025-01-02"].valid_points == 0
    assert summary_by_date["2025-01-02"].missing_points == 2


def test_nasa_power_fetches_one_parameter_per_request_and_merges() -> None:
    requested_params: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        param = request.url.params["parameters"]
        requested_params.append(param)
        return httpx.Response(
            200,
            json={
                "header": {"title": "NASA POWER", "fill_value": -999.0},
                "parameters": {param: {"units": "C" if param == "T2M" else "%", "longname": param}},
                "features": [
                    {
                        "geometry": {"type": "Point", "coordinates": [78.0, 11.0]},
                        "properties": {"parameter": {param: {"20250101": 25.0 if param == "T2M" else 70.0}}},
                    }
                ],
            },
        )

    client = NasaPowerClient(
        settings=_make_settings(),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    result = client.fetch_regional_daily(
        start_date=date(2025, 1, 1),
        end_date=date(2025, 1, 1),
        lat_min=11.0,
        lat_max=13.0,
        lon_min=78.0,
        lon_max=80.0,
        parameters=["T2M", "RH2M"],
    )

    assert requested_params == ["T2M", "RH2M"]
    assert result.grid_points_count == 1
    assert set(result.parameters_metadata.keys()) == {"T2M", "RH2M"}
    assert len(result.daily_summary) == 2


def test_nasa_power_handles_timeout_http_error_and_bad_json() -> None:
    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    timeout_client = NasaPowerClient(
        settings=_make_settings(),
        http_client=httpx.Client(transport=httpx.MockTransport(timeout_handler)),
    )
    with pytest.raises(ProviderTimeoutError):
        timeout_client.fetch_regional_daily(
            start_date=date(2025, 1, 1),
            end_date=date(2025, 1, 2),
            lat_min=11,
            lat_max=14,
            lon_min=78,
            lon_max=81,
            parameters=["T2M"],
        )

    def error_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="Service Unavailable")

    error_client = NasaPowerClient(
        settings=_make_settings(),
        http_client=httpx.Client(transport=httpx.MockTransport(error_handler)),
    )
    with pytest.raises(ProviderUpstreamError, match="503"):
        error_client.fetch_regional_daily(
            start_date=date(2025, 1, 1),
            end_date=date(2025, 1, 2),
            lat_min=11,
            lat_max=14,
            lon_min=78,
            lon_max=81,
            parameters=["T2M"],
        )

    def bad_json_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json")

    bad_json_client = NasaPowerClient(
        settings=_make_settings(),
        http_client=httpx.Client(transport=httpx.MockTransport(bad_json_handler)),
    )
    with pytest.raises(ProviderUpstreamError, match="malformed JSON"):
        bad_json_client.fetch_regional_daily(
            start_date=date(2025, 1, 1),
            end_date=date(2025, 1, 2),
            lat_min=11,
            lat_max=14,
            lon_min=78,
            lon_max=81,
            parameters=["T2M"],
        )
