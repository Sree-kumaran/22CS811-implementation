"""Unit tests for timestamp/numeric/coordinate validation, units, staleness, and dedup keys."""

from datetime import datetime, timedelta, timezone
import math

import pytest

from app.core.config import ConfigurationError, load_settings
from app.providers.nasa_power import NasaPowerResult, WeatherRegionBounds, WeatherRecord
from app.providers.openaq import OpenAQLocation, OpenAQObservation
from app.services.data_validation import (
    build_dedup_key,
    compute_expires_at,
    convert_unit_explicit,
    is_observation_stale,
    parse_timestamp_to_utc,
    validate_coordinates,
    validate_nasa_power_record,
    validate_openaq_observation,
)

NOW = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)


def _settings():
    return load_settings(_env_file=None, app_env="test")


def _sample_location() -> OpenAQLocation:
    return OpenAQLocation(
        location_id=2178,
        name="Velachery",
        locality="Chennai",
        country_code="IN",
        country_name="India",
        timezone="Asia/Kolkata",
        latitude=12.99,
        longitude=80.22,
        provider_name="CPCB",
        first_updated=None,
        last_updated=None,
        parameters=["pm25"],
    )


def test_parse_timestamp_normalizes_formats_to_utc() -> None:
    z_dt = parse_timestamp_to_utc("2026-12-20T10:30:00Z")
    assert z_dt == datetime(2026, 12, 20, 10, 30, tzinfo=timezone.utc)

    offset_dt = parse_timestamp_to_utc("2026-12-20T16:00:00+05:30")
    assert offset_dt == datetime(2026, 12, 20, 10, 30, tzinfo=timezone.utc)

    iso_date = parse_timestamp_to_utc("2026-12-20")
    assert iso_date == datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc)

    compact = parse_timestamp_to_utc("20261220")
    assert compact == datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc)

    assert parse_timestamp_to_utc("not-a-timestamp") is None
    assert parse_timestamp_to_utc("") is None
    assert parse_timestamp_to_utc(None) is None


def test_openaq_validation_rejects_nan_inf_future_and_bad_coords() -> None:
    settings = _settings()
    loc = _sample_location()

    for bad_value in (math.nan, math.inf, -math.inf):
        obs = OpenAQObservation(
            location_id=2178,
            sensor_id=1,
            parameter="pm25",
            display_name="PM2.5",
            value=bad_value,
            unit="µg/m³",
            observed_at_utc="2026-12-20T11:00:00Z",
            observed_at_local=None,
            latitude=12.99,
            longitude=80.22,
        )
        norm, rej = validate_openaq_observation(obs, loc, settings=settings, retrieved_at_utc=NOW)
        assert norm is None and rej is not None and rej.reason_code == "invalid_numeric"

    future_obs = OpenAQObservation(
        location_id=2178,
        sensor_id=1,
        parameter="pm25",
        display_name="PM2.5",
        value=25.0,
        unit="µg/m³",
        observed_at_utc=(NOW + timedelta(hours=2)).isoformat(),
        observed_at_local=None,
        latitude=12.99,
        longitude=80.22,
    )
    norm, rej = validate_openaq_observation(future_obs, loc, settings=settings, retrieved_at_utc=NOW)
    assert norm is None and rej is not None and rej.reason_code == "future_timestamp"

    bad_coord_obs = OpenAQObservation(
        location_id=2178,
        sensor_id=1,
        parameter="pm25",
        display_name="PM2.5",
        value=25.0,
        unit="µg/m³",
        observed_at_utc="2026-12-20T11:00:00Z",
        observed_at_local=None,
        latitude=95.0,
        longitude=80.22,
    )
    norm, rej = validate_openaq_observation(bad_coord_obs, loc, settings=settings, retrieved_at_utc=NOW)
    assert norm is None and rej is not None and rej.reason_code == "invalid_coordinates"

    assert validate_coordinates(None, None) == (True, None, None)
    assert validate_coordinates(12.0, None)[0] is False


def test_nasa_power_minus_999_sentinel_is_rejected() -> None:
    settings = _settings()
    result = NasaPowerResult(
        region_bounds=WeatherRegionBounds(lat_min=11, lat_max=14, lon_min=78, lon_max=81),
        start_date="2026-12-18",
        end_date="2026-12-18",
        community="RE",
        grid_points_count=1,
        fill_value=-999.0,
        parameters_metadata={},
        records=[],
        daily_summary=[],
        source_title="Test",
    )
    sentinel_rec = WeatherRecord(
        date="2026-12-18",
        parameter="T2M",
        parameter_label="Temp",
        value=-999.0,
        is_missing=False,
        unit="C",
        latitude=12.0,
        longitude=79.0,
    )
    norm, rej = validate_nasa_power_record(sentinel_rec, result, settings=settings, retrieved_at_utc=NOW)
    assert norm is None and rej is not None and rej.reason_code == "missing_sentinel"


def test_explicit_unit_conversion_and_incompatible_unit_guard() -> None:
    val, unit = convert_unit_explicit(0.05, "mg/m³", "µg/m³")
    assert val == pytest.approx(50.0)
    assert unit == "µg/m³"

    with pytest.raises(ValueError, match="Incompatible"):
        convert_unit_explicit(1.2, "ppm", "µg/m³")


def test_staleness_expiration_and_dedup_key_stability() -> None:
    old_ts = NOW - timedelta(hours=30)
    assert is_observation_stale(old_ts, NOW, freshness_hours=24) is True
    assert is_observation_stale(NOW - timedelta(hours=6), NOW, freshness_hours=24) is False

    exp = compute_expires_at(NOW, retention_hours=72)
    assert exp == NOW + timedelta(hours=72)

    # Identical identity yields identical key independent of retrieval time or value
    k1 = build_dedup_key(
        provider="openaq",
        data_classification="station_observation",
        spatial_id="openaq_loc_2178",
        sensor_id=10,
        parameter="pm25",
        observed_at_utc=NOW,
    )
    k2 = build_dedup_key(
        provider="openaq",
        data_classification="station_observation",
        spatial_id="openaq_loc_2178",
        sensor_id=10,
        parameter="pm25",
        observed_at_utc=NOW,
    )
    assert k1 == k2


def test_pipeline_config_rejects_invalid_retention_values() -> None:
    with pytest.raises(ConfigurationError):
        load_settings(_env_file=None, raw_data_retention_hours=0)
    with pytest.raises(ConfigurationError):
        load_settings(_env_file=None, max_ingestion_batch_size=0)
