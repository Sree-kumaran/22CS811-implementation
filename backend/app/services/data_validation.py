"""Centralized validation, normalization, unit handling, and deduplication keys."""

from datetime import date, datetime, timedelta, timezone
import hashlib
import math
from typing import Any
from uuid import uuid4

from app.api.schemas.data_pipeline import (
    NormalizedObservation,
    RejectedRecord,
)
from app.core.config import Settings
from app.providers.nasa_power import (
    NASA_POWER_DEFAULT_FILL_VALUE,
    SUPPORTED_PARAMETERS as NASA_POWER_SUPPORTED_PARAMETERS,
    NasaPowerResult,
    WeatherRecord,
)
from app.providers.openaq import OpenAQLocation, OpenAQObservation

# Explicit, lossless unit conversion factors (only compatible physical dimensions).
# Never convert between incompatible units (e.g., ppm vs µg/m³ without T/P & molar mass).
_EXPLICIT_UNIT_CONVERSIONS: dict[tuple[str, str], float] = {
    ("mg/m³", "µg/m³"): 1000.0,
    ("mg/m3", "µg/m³"): 1000.0,
}


def convert_unit_explicit(
    value: float,
    from_unit: str | None,
    to_unit: str,
) -> tuple[float, str]:
    """Convert a numeric value only when an explicit documented factor exists.

    Raises ValueError for incompatible or unknown unit pairs rather than silently converting.
    """
    if from_unit is None:
        raise ValueError("Cannot convert a measurement with missing source unit.")
    source = from_unit.strip()
    target = to_unit.strip()
    if source == target:
        return value, target
    factor = _EXPLICIT_UNIT_CONVERSIONS.get((source.lower(), target))
    if factor is None:
        raise ValueError(f"Incompatible or unsupported unit conversion: '{source}' -> '{target}'.")
    return value * factor, target


def parse_timestamp_to_utc(raw_timestamp: object) -> datetime | None:
    """Parse ISO-8601 datetime or YYYY-MM-DD / YYYYMMDD date into timezone-aware UTC.

    Returns None for missing or malformed timestamps.
    """
    if isinstance(raw_timestamp, datetime):
        if raw_timestamp.tzinfo is None:
            return raw_timestamp.replace(tzinfo=timezone.utc)
        return raw_timestamp.astimezone(timezone.utc)

    if isinstance(raw_timestamp, date):
        return datetime(
            raw_timestamp.year,
            raw_timestamp.month,
            raw_timestamp.day,
            tzinfo=timezone.utc,
        )

    if not isinstance(raw_timestamp, str):
        return None

    text = raw_timestamp.strip()
    if not text:
        return None

    # Compact YYYYMMDD format (used by NASA POWER)
    if len(text) == 8 and text.isdigit():
        try:
            parsed_date = date(int(text[0:4]), int(text[4:6]), int(text[6:8]))
            return datetime(
                parsed_date.year,
                parsed_date.month,
                parsed_date.day,
                tzinfo=timezone.utc,
            )
        except ValueError:
            return None

    # ISO-8601 date-only YYYY-MM-DD
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        try:
            parsed_date = date.fromisoformat(text)
            return datetime(
                parsed_date.year,
                parsed_date.month,
                parsed_date.day,
                tzinfo=timezone.utc,
            )
        except ValueError:
            return None

    # ISO-8601 datetime (supports trailing 'Z' and explicit offsets)
    normalized = f"{text[:-1]}+00:00" if text.endswith("Z") else text
    try:
        parsed_dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None

    if parsed_dt.tzinfo is None:
        return parsed_dt.replace(tzinfo=timezone.utc)
    return parsed_dt.astimezone(timezone.utc)


def is_valid_numeric(value: object) -> bool:
    """Return True iff value is a finite real number (excluding booleans, NaN, Inf)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def validate_coordinates(
    latitude: object,
    longitude: object,
) -> tuple[bool, float | None, float | None]:
    """Validate optional coordinate pair; allows both None, rejects partial/invalid values."""
    if latitude is None and longitude is None:
        return True, None, None
    if not is_valid_numeric(latitude) or not is_valid_numeric(longitude):
        return False, None, None
    lat = float(latitude)  # type: ignore[arg-type]
    lon = float(longitude)  # type: ignore[arg-type]
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return False, None, None
    return True, lat, lon


def compute_expires_at(reference_utc: datetime, retention_hours: int) -> datetime:
    """Compute deterministic UTC expiration timestamp from a reference UTC time."""
    if reference_utc.tzinfo is None:
        reference_utc = reference_utc.replace(tzinfo=timezone.utc)
    return reference_utc.astimezone(timezone.utc) + timedelta(hours=retention_hours)


def is_observation_stale(
    observed_at_utc: datetime,
    reference_utc: datetime,
    freshness_hours: int,
) -> bool:
    """Return True if observed_at_utc is older than freshness_hours before reference_utc."""
    obs = (
        observed_at_utc.replace(tzinfo=timezone.utc)
        if observed_at_utc.tzinfo is None
        else observed_at_utc.astimezone(timezone.utc)
    )
    ref = (
        reference_utc.replace(tzinfo=timezone.utc)
        if reference_utc.tzinfo is None
        else reference_utc.astimezone(timezone.utc)
    )
    return obs < (ref - timedelta(hours=freshness_hours))


def build_dedup_key(
    *,
    provider: str,
    data_classification: str,
    spatial_id: str,
    parameter: str,
    observed_at_utc: datetime,
    sensor_id: int | None = None,
) -> str:
    """Generate a deterministic SHA-256 identity key independent of retrieval time or value.

    Excluding value/unit allows MongoDB's unique index to detect conflicting revisions
    rather than silently duplicating or overwriting existing records.
    """
    ts_iso = observed_at_utc.astimezone(timezone.utc).isoformat()
    parts = [
        provider.strip().lower(),
        data_classification,
        spatial_id.strip(),
        str(sensor_id) if sensor_id is not None else "",
        parameter.strip(),
        ts_iso,
    ]
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return digest


def validate_openaq_observation(
    obs: OpenAQObservation,
    location: OpenAQLocation | None,
    *,
    settings: Settings,
    retrieved_at_utc: datetime,
) -> tuple[NormalizedObservation | None, RejectedRecord | None]:
    """Validate and normalize one OpenAQ v3 station observation."""
    source_id = f"location:{obs.location_id}/sensor:{obs.sensor_id}"

    param_raw = str(obs.parameter or "").strip().lower()
    if not param_raw:
        return None, RejectedRecord(
            provider="openaq",
            reason_code="invalid_parameter",
            message="Missing pollutant parameter name.",
            source_identifier=source_id,
        )

    if not is_valid_numeric(obs.value):
        return None, RejectedRecord(
            provider="openaq",
            reason_code="invalid_numeric",
            message="Observation value must be a finite number.",
            parameter=param_raw,
            source_identifier=source_id,
        )

    original_ts = obs.observed_at_utc or obs.observed_at_local or ""
    observed_at_utc = parse_timestamp_to_utc(original_ts)
    if observed_at_utc is None:
        return None, RejectedRecord(
            provider="openaq",
            reason_code="invalid_timestamp",
            message="Observation timestamp is missing or malformed.",
            parameter=param_raw,
            source_identifier=source_id,
        )

    max_allowed = retrieved_at_utc + timedelta(
        minutes=settings.future_timestamp_skew_minutes
    )
    if observed_at_utc > max_allowed:
        return None, RejectedRecord(
            provider="openaq",
            reason_code="future_timestamp",
            message=(
                f"Observation timestamp exceeds allowed clock skew "
                f"({settings.future_timestamp_skew_minutes} minutes)."
            ),
            parameter=param_raw,
            source_identifier=source_id,
        )

    coords_ok, lat, lon = validate_coordinates(obs.latitude, obs.longitude)
    if not coords_ok:
        return None, RejectedRecord(
            provider="openaq",
            reason_code="invalid_coordinates",
            message="Observation coordinates are outside valid WGS84 bounds.",
            parameter=param_raw,
            source_identifier=source_id,
        )

    spatial_id = f"openaq_loc_{obs.location_id}"
    dedup_key = build_dedup_key(
        provider="openaq",
        data_classification="station_observation",
        spatial_id=spatial_id,
        sensor_id=obs.sensor_id,
        parameter=param_raw,
        observed_at_utc=observed_at_utc,
    )

    expires_at_utc = compute_expires_at(
        retrieved_at_utc, settings.raw_data_retention_hours
    )
    stale = is_observation_stale(
        observed_at_utc, retrieved_at_utc, settings.data_freshness_hours
    )

    metadata: dict[str, Any] = {
        "source_name": obs.source,
        "observed_at_local": obs.observed_at_local,
    }
    if location is not None:
        metadata["location_name"] = location.name
        metadata["locality"] = location.locality
        metadata["country_code"] = location.country_code
        metadata["provider_network"] = location.provider_name
        metadata["timezone"] = location.timezone

    val = float(obs.value)
    unit = obs.unit.strip() if isinstance(obs.unit, str) and obs.unit.strip() else None

    return (
        NormalizedObservation(
            record_id=str(uuid4()),
            dedup_key=dedup_key,
            provider="openaq",
            data_classification="station_observation",
            location_id=obs.location_id,
            sensor_id=obs.sensor_id,
            spatial_id=spatial_id,
            latitude=lat,
            longitude=lon,
            parameter=param_raw,
            display_name=obs.display_name,
            value=val,
            unit=unit,
            original_value=val,
            original_unit=unit,
            original_timestamp=original_ts,
            observed_at_utc=observed_at_utc,
            retrieved_at_utc=retrieved_at_utc,
            expires_at_utc=expires_at_utc,
            is_stale=stale,
            metadata=metadata,
        ),
        None,
    )


def validate_nasa_power_record(
    record: WeatherRecord,
    result: NasaPowerResult,
    *,
    settings: Settings,
    retrieved_at_utc: datetime,
) -> tuple[NormalizedObservation | None, RejectedRecord | None]:
    """Validate and normalize one NASA POWER gridded daily meteorological record."""
    param_code = str(record.parameter or "").strip().upper()
    source_id = f"grid:{record.latitude},{record.longitude}/{record.date}/{param_code}"

    if param_code not in NASA_POWER_SUPPORTED_PARAMETERS:
        return None, RejectedRecord(
            provider="nasa_power",
            reason_code="invalid_parameter",
            message=f"Unsupported meteorological parameter '{param_code}'.",
            parameter=param_code or None,
            source_identifier=source_id,
        )

    if record.is_missing or record.value is None:
        return None, RejectedRecord(
            provider="nasa_power",
            reason_code="missing_sentinel",
            message="Missing value or NASA POWER -999 sentinel excluded from persistence.",
            parameter=param_code,
            source_identifier=source_id,
        )

    if not is_valid_numeric(record.value):
        return None, RejectedRecord(
            provider="nasa_power",
            reason_code="invalid_numeric",
            message="Meteorological value must be a finite number.",
            parameter=param_code,
            source_identifier=source_id,
        )

    numeric_value = float(record.value)
    if (
        numeric_value == result.fill_value
        or numeric_value == NASA_POWER_DEFAULT_FILL_VALUE
    ):
        return None, RejectedRecord(
            provider="nasa_power",
            reason_code="missing_sentinel",
            message="NASA POWER missing-data sentinel (-999) excluded from persistence.",
            parameter=param_code,
            source_identifier=source_id,
        )

    observed_at_utc = parse_timestamp_to_utc(record.date)
    if observed_at_utc is None:
        return None, RejectedRecord(
            provider="nasa_power",
            reason_code="invalid_timestamp",
            message="Meteorological observation date is missing or malformed.",
            parameter=param_code,
            source_identifier=source_id,
        )

    max_allowed = retrieved_at_utc + timedelta(
        minutes=settings.future_timestamp_skew_minutes
    )
    if observed_at_utc > max_allowed:
        return None, RejectedRecord(
            provider="nasa_power",
            reason_code="future_timestamp",
            message=(
                f"Observation date exceeds allowed clock skew "
                f"({settings.future_timestamp_skew_minutes} minutes)."
            ),
            parameter=param_code,
            source_identifier=source_id,
        )

    coords_ok, lat, lon = validate_coordinates(record.latitude, record.longitude)
    if not coords_ok:
        return None, RejectedRecord(
            provider="nasa_power",
            reason_code="invalid_coordinates",
            message="Grid coordinates are outside valid WGS84 bounds.",
            parameter=param_code,
            source_identifier=source_id,
        )

    spatial_id = (
        f"nasa_grid_{lat:.2f}_{lon:.2f}"
        if lat is not None and lon is not None
        else f"nasa_region_{result.region_bounds.lat_min}_{result.region_bounds.lon_min}"
    )

    dedup_key = build_dedup_key(
        provider="nasa_power",
        data_classification="meteorological_observation",
        spatial_id=spatial_id,
        parameter=param_code,
        observed_at_utc=observed_at_utc,
    )

    expires_at_utc = compute_expires_at(
        retrieved_at_utc, settings.raw_data_retention_hours
    )
    stale = is_observation_stale(
        observed_at_utc, retrieved_at_utc, settings.meteorology_freshness_hours
    )
    unit = record.unit.strip() if isinstance(record.unit, str) and record.unit.strip() else None

    return (
        NormalizedObservation(
            record_id=str(uuid4()),
            dedup_key=dedup_key,
            provider="nasa_power",
            data_classification="meteorological_observation",
            location_id=None,
            sensor_id=None,
            spatial_id=spatial_id,
            latitude=lat,
            longitude=lon,
            parameter=param_code,
            display_name=record.parameter_label,
            value=numeric_value,
            unit=unit,
            original_value=numeric_value,
            original_unit=unit,
            original_timestamp=record.date,
            observed_at_utc=observed_at_utc,
            retrieved_at_utc=retrieved_at_utc,
            expires_at_utc=expires_at_utc,
            is_stale=stale,
            metadata={
                "source_name": result.source,
                "source_title": result.source_title,
                "community": result.community,
                "temporal_resolution": result.temporal_resolution,
                "spatial_representation": result.spatial_representation,
                "disclaimer": result.disclaimer,
                "region_bounds": {
                    "lat_min": result.region_bounds.lat_min,
                    "lat_max": result.region_bounds.lat_max,
                    "lon_min": result.region_bounds.lon_min,
                    "lon_max": result.region_bounds.lon_max,
                },
            },
        ),
        None,
    )
