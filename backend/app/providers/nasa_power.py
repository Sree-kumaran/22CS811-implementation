"""NASA POWER regional daily meteorological data provider adapter."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
import logging
import math
import time
from typing import Any

import httpx

from app.core.config import Settings
from app.providers.exceptions import (
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUpstreamError,
    ProviderValidationError,
)

logger = logging.getLogger(__name__)

NASA_POWER_SOURCE_NAME = "NASA POWER"
NASA_POWER_TEMPORAL_RESOLUTION = "daily"
NASA_POWER_SPATIAL_REPRESENTATION = "gridded_regional"
NASA_POWER_DEFAULT_FILL_VALUE = -999.0
MIN_REGION_SPAN_DEG = 2.0
MAX_REGION_SPAN_DEG = 10.0
MAX_DATE_RANGE_DAYS = 366

SUPPORTED_PARAMETERS: dict[str, str] = {
    "T2M": "Temperature at 2 Meters",
    "T2M_MAX": "Maximum Temperature at 2 Meters",
    "T2M_MIN": "Minimum Temperature at 2 Meters",
    "RH2M": "Relative Humidity at 2 Meters",
    "WS2M": "Wind Speed at 2 Meters",
    "WD2M": "Wind Direction at 2 Meters",
    "PRECTOTCORR": "Precipitation Corrected",
    "PS": "Surface Pressure",
    "ALLSKY_SFC_SW_DWN": "All Sky Surface Shortwave Downward Irradiance",
}

DEFAULT_PARAMETERS: list[str] = ["T2M", "RH2M", "WS2M", "PRECTOTCORR"]
SUPPORTED_COMMUNITIES: set[str] = {"RE", "SB", "AG"}

METEOROLOGY_DISCLAIMER = (
    "Gridded/regional daily meteorological data from NASA POWER — not live "
    "ground-station measurements."
)


@dataclass(frozen=True)
class WeatherRegionBounds:
    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float


@dataclass(frozen=True)
class WeatherParameterMeta:
    code: str
    longname: str
    unit: str | None


@dataclass(frozen=True)
class WeatherRecord:
    date: str
    parameter: str
    parameter_label: str
    value: float | None
    is_missing: bool
    unit: str | None
    latitude: float | None
    longitude: float | None
    source: str = NASA_POWER_SOURCE_NAME
    temporal_resolution: str = NASA_POWER_TEMPORAL_RESOLUTION
    spatial_representation: str = NASA_POWER_SPATIAL_REPRESENTATION


@dataclass(frozen=True)
class DailyParameterSummary:
    date: str
    parameter: str
    parameter_label: str
    unit: str | None
    mean: float | None
    min_value: float | None
    max_value: float | None
    valid_points: int
    missing_points: int


@dataclass(frozen=True)
class NasaPowerResult:
    region_bounds: WeatherRegionBounds
    start_date: str
    end_date: str
    community: str
    grid_points_count: int
    fill_value: float
    parameters_metadata: dict[str, WeatherParameterMeta]
    records: list[WeatherRecord]
    daily_summary: list[DailyParameterSummary]
    source_title: str | None
    source: str = NASA_POWER_SOURCE_NAME
    temporal_resolution: str = NASA_POWER_TEMPORAL_RESOLUTION
    spatial_representation: str = NASA_POWER_SPATIAL_REPRESENTATION
    disclaimer: str = METEOROLOGY_DISCLAIMER


def _format_iso_date(raw_yyyymmdd: str) -> str:
    cleaned = str(raw_yyyymmdd).strip()
    if len(cleaned) == 8 and cleaned.isdigit():
        return f"{cleaned[0:4]}-{cleaned[4:6]}-{cleaned[6:8]}"
    return cleaned


def _is_missing_value(raw_value: object, fill_value: float) -> bool:
    if raw_value is None or isinstance(raw_value, bool):
        return True
    if not isinstance(raw_value, (int, float)):
        return True
    numeric = float(raw_value)
    if math.isnan(numeric) or math.isinf(numeric):
        return True
    return numeric == fill_value or numeric == NASA_POWER_DEFAULT_FILL_VALUE


def validate_nasa_power_params(
    *,
    start_date: date,
    end_date: date,
    lat_min: float,
    lat_max: float,
    lon_min: float,
    lon_max: float,
    parameters: list[str],
    community: str = "RE",
) -> list[str]:
    """Validate dates, geographic bounds, minimum span, community, and parameter codes."""
    if start_date > end_date:
        raise ProviderValidationError(
            provider="nasa_power",
            message="start_date must be on or before end_date.",
        )

    day_span = (end_date - start_date).days + 1
    if day_span > MAX_DATE_RANGE_DAYS:
        raise ProviderValidationError(
            provider="nasa_power",
            message=f"Date range cannot exceed {MAX_DATE_RANGE_DAYS} days per request.",
        )

    if not (-90.0 <= lat_min <= 90.0 and -90.0 <= lat_max <= 90.0):
        raise ProviderValidationError(
            provider="nasa_power",
            message="Latitude bounds must be within [-90, 90].",
        )
    if not (-180.0 <= lon_min <= 180.0 and -180.0 <= lon_max <= 180.0):
        raise ProviderValidationError(
            provider="nasa_power",
            message="Longitude bounds must be within [-180, 180].",
        )
    if lat_min >= lat_max:
        raise ProviderValidationError(
            provider="nasa_power",
            message="lat_min must be strictly less than lat_max.",
        )
    if lon_min >= lon_max:
        raise ProviderValidationError(
            provider="nasa_power",
            message="lon_min must be strictly less than lon_max.",
        )

    lat_span = lat_max - lat_min
    lon_span = lon_max - lon_min
    if lat_span < MIN_REGION_SPAN_DEG or lon_span < MIN_REGION_SPAN_DEG:
        raise ProviderValidationError(
            provider="nasa_power",
            message=(
                f"NASA POWER regional queries require at least a {MIN_REGION_SPAN_DEG:.0f}° "
                "span in both latitude and longitude."
            ),
        )
    if lat_span > MAX_REGION_SPAN_DEG or lon_span > MAX_REGION_SPAN_DEG:
        raise ProviderValidationError(
            provider="nasa_power",
            message=(
                f"Regional bounds cannot exceed a {MAX_REGION_SPAN_DEG:.0f}° span "
                "in latitude or longitude per request."
            ),
        )

    normalized_community = community.strip().upper()
    if normalized_community not in SUPPORTED_COMMUNITIES:
        allowed = ", ".join(sorted(SUPPORTED_COMMUNITIES))
        raise ProviderValidationError(
            provider="nasa_power",
            message=f"Unsupported community '{community}'. Choose one of: {allowed}.",
        )

    normalized_params: list[str] = []
    seen: set[str] = set()
    for raw in parameters:
        code = raw.strip().upper()
        if not code:
            continue
        if code not in SUPPORTED_PARAMETERS:
            allowed = ", ".join(sorted(SUPPORTED_PARAMETERS.keys()))
            raise ProviderValidationError(
                provider="nasa_power",
                message=f"Unsupported NASA POWER parameter '{code}'. Allowed: {allowed}.",
            )
        if code not in seen:
            seen.add(code)
            normalized_params.append(code)

    if not normalized_params:
        raise ProviderValidationError(
            provider="nasa_power",
            message="At least one valid NASA POWER parameter must be requested.",
        )

    return normalized_params


class NasaPowerClient:
    """HTTP client wrapper for the unauthenticated NASA POWER regional daily endpoint."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._base_url = settings.nasa_power_base_url.rstrip("/")
        self._timeout = httpx.Timeout(
            connect=settings.external_connect_timeout_seconds,
            read=settings.external_read_timeout_seconds,
            write=settings.external_connect_timeout_seconds,
            pool=settings.external_connect_timeout_seconds,
        )
        self._http_client = http_client

    def fetch_regional_daily(
        self,
        *,
        start_date: date,
        end_date: date,
        lat_min: float,
        lat_max: float,
        lon_min: float,
        lon_max: float,
        parameters: list[str] | None = None,
        community: str = "RE",
    ) -> NasaPowerResult:
        """Fetch and normalize regional daily gridded meteorological data."""
        requested_params = parameters if parameters is not None else DEFAULT_PARAMETERS
        normalized_params = validate_nasa_power_params(
            start_date=start_date,
            end_date=end_date,
            lat_min=lat_min,
            lat_max=lat_max,
            lon_min=lon_min,
            lon_max=lon_max,
            parameters=requested_params,
            community=community,
        )
        normalized_community = community.strip().upper()

        # NASA POWER does not use or accept an API key.
        # Note: The regional daily endpoint accepts at most 1 parameter per HTTP submission,
        # so we fetch each requested parameter individually and merge the normalized output.
        headers = {"Accept": "application/json"}

        merged_metadata: dict[str, WeatherParameterMeta] = {}
        merged_records: list[WeatherRecord] = []
        merged_daily_summary: list[DailyParameterSummary] = []
        unique_grid_points: set[tuple[float | None, float | None]] = set()
        source_title: str | None = None
        fill_value = NASA_POWER_DEFAULT_FILL_VALUE

        for param_code in normalized_params:
            query_params = {
                "start": start_date.strftime("%Y%m%d"),
                "end": end_date.strftime("%Y%m%d"),
                "latitude-min": lat_min,
                "latitude-max": lat_max,
                "longitude-min": lon_min,
                "longitude-max": lon_max,
                "community": normalized_community,
                "parameters": param_code,
                "format": "JSON",
            }

            start = time.monotonic()
            try:
                if self._http_client is not None:
                    response = self._http_client.get(
                        self._base_url,
                        params=query_params,
                        headers=headers,
                        timeout=self._timeout,
                    )
                else:
                    with httpx.Client(timeout=self._timeout) as client:
                        response = client.get(
                            self._base_url, params=query_params, headers=headers
                        )
            except httpx.TimeoutException as exc:
                logger.warning("NASA POWER request timed out: param=%s", param_code)
                raise ProviderTimeoutError(
                    provider="nasa_power",
                    message=(
                        "NASA POWER API request timed out. Try a smaller date range "
                        "or retry shortly."
                    ),
                ) from exc
            except httpx.RequestError as exc:
                logger.warning(
                    "NASA POWER network error: param=%s error=%s",
                    param_code,
                    type(exc).__name__,
                )
                raise ProviderUpstreamError(
                    provider="nasa_power",
                    message="Unable to connect to NASA POWER API due to a network error.",
                ) from exc

            elapsed_ms = (time.monotonic() - start) * 1000
            logger.info(
                "NASA POWER request completed: status=%d elapsed_ms=%.0f param=%s",
                response.status_code,
                elapsed_ms,
                param_code,
            )

            if response.status_code == 429:
                raise ProviderRateLimitError(
                    provider="nasa_power",
                    message="NASA POWER API rate limit reached. Please wait before retrying.",
                )
            if response.status_code >= 400:
                upstream_detail = ""
                try:
                    err_json = response.json()
                    if isinstance(err_json, dict) and isinstance(err_json.get("messages"), list):
                        msgs = [str(m).strip() for m in err_json["messages"] if str(m).strip()]
                        if msgs:
                            upstream_detail = f" ({'; '.join(msgs[:2])})"
                except ValueError:
                    pass
                raise ProviderUpstreamError(
                    provider="nasa_power",
                    message=(
                        f"NASA POWER API returned an upstream HTTP {response.status_code} "
                        f"error{upstream_detail}."
                    ),
                )

            try:
                payload = response.json()
            except ValueError as exc:
                logger.warning("NASA POWER returned invalid JSON: param=%s", param_code)
                raise ProviderUpstreamError(
                    provider="nasa_power",
                    message="NASA POWER API returned malformed JSON.",
                ) from exc

            if not isinstance(payload, dict):
                raise ProviderUpstreamError(
                    provider="nasa_power",
                    message="NASA POWER API returned an unexpected response structure.",
                )

            partial = self._parse_payload(
                payload=payload,
                bounds=WeatherRegionBounds(
                    lat_min=lat_min,
                    lat_max=lat_max,
                    lon_min=lon_min,
                    lon_max=lon_max,
                ),
                start_date=start_date.isoformat(),
                end_date=end_date.isoformat(),
                community=normalized_community,
                requested_params=[param_code],
            )
            source_title = source_title or partial.source_title
            fill_value = partial.fill_value
            merged_metadata.update(partial.parameters_metadata)
            merged_records.extend(partial.records)
            merged_daily_summary.extend(partial.daily_summary)
            for rec in partial.records:
                unique_grid_points.add((rec.latitude, rec.longitude))

        merged_daily_summary.sort(key=lambda item: (item.date, item.parameter))
        return NasaPowerResult(
            region_bounds=WeatherRegionBounds(
                lat_min=lat_min,
                lat_max=lat_max,
                lon_min=lon_min,
                lon_max=lon_max,
            ),
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            community=normalized_community,
            grid_points_count=len(unique_grid_points),
            fill_value=fill_value,
            parameters_metadata=merged_metadata,
            records=merged_records,
            daily_summary=merged_daily_summary,
            source_title=source_title,
        )

    def _parse_payload(
        self,
        *,
        payload: dict[str, Any],
        bounds: WeatherRegionBounds,
        start_date: str,
        end_date: str,
        community: str,
        requested_params: list[str],
    ) -> NasaPowerResult:
        header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
        fill_raw = header.get("fill_value", NASA_POWER_DEFAULT_FILL_VALUE)
        fill_value = (
            float(fill_raw)
            if isinstance(fill_raw, (int, float)) and not isinstance(fill_raw, bool)
            else NASA_POWER_DEFAULT_FILL_VALUE
        )
        source_title = str(header["title"]).strip() if header.get("title") else None

        raw_meta = (
            payload.get("parameters")
            if isinstance(payload.get("parameters"), dict)
            else {}
        )
        parameters_metadata: dict[str, WeatherParameterMeta] = {}
        for code in requested_params:
            info = raw_meta.get(code) if isinstance(raw_meta.get(code), dict) else {}
            unit_raw = info.get("units")
            unit = str(unit_raw).strip() if unit_raw is not None and str(unit_raw).strip() else None
            longname = str(info.get("longname") or SUPPORTED_PARAMETERS[code]).strip()
            parameters_metadata[code] = WeatherParameterMeta(
                code=code,
                longname=longname,
                unit=unit,
            )

        # Regional endpoint returns GeoJSON FeatureCollection with `features`.
        features: list[dict[str, Any]] = []
        if isinstance(payload.get("features"), list):
            features = [item for item in payload["features"] if isinstance(item, dict)]
        elif isinstance(payload.get("properties"), dict):
            features = [
                {
                    "geometry": payload.get("geometry") or {},
                    "properties": payload["properties"],
                }
            ]

        records: list[WeatherRecord] = []
        grouped_values: dict[tuple[str, str], list[float]] = defaultdict(list)
        missing_counts: dict[tuple[str, str], int] = defaultdict(int)

        for feature in features:
            geom = feature.get("geometry") if isinstance(feature.get("geometry"), dict) else {}
            coords = geom.get("coordinates") if isinstance(geom.get("coordinates"), list) else []
            lon = float(coords[0]) if len(coords) >= 2 and isinstance(coords[0], (int, float)) else None
            lat = float(coords[1]) if len(coords) >= 2 and isinstance(coords[1], (int, float)) else None

            props = (
                feature.get("properties")
                if isinstance(feature.get("properties"), dict)
                else {}
            )
            param_map = (
                props.get("parameter")
                if isinstance(props.get("parameter"), dict)
                else {}
            )

            for code in requested_params:
                series = param_map.get(code)
                if not isinstance(series, dict):
                    continue
                meta = parameters_metadata[code]
                for raw_date, raw_val in sorted(series.items()):
                    iso_date = _format_iso_date(str(raw_date))
                    is_missing = _is_missing_value(raw_val, fill_value)
                    clean_val = None if is_missing else float(raw_val)

                    records.append(
                        WeatherRecord(
                            date=iso_date,
                            parameter=code,
                            parameter_label=meta.longname,
                            value=clean_val,
                            is_missing=is_missing,
                            unit=meta.unit,
                            latitude=lat,
                            longitude=lon,
                        )
                    )

                    bucket = (iso_date, code)
                    if is_missing:
                        missing_counts[bucket] += 1
                    else:
                        grouped_values[bucket].append(clean_val)  # type: ignore[arg-type]

        all_buckets = sorted(set(grouped_values.keys()) | set(missing_counts.keys()))
        daily_summary: list[DailyParameterSummary] = []
        for iso_date, code in all_buckets:
            vals = grouped_values.get((iso_date, code), [])
            miss = missing_counts.get((iso_date, code), 0)
            meta = parameters_metadata[code]
            daily_summary.append(
                DailyParameterSummary(
                    date=iso_date,
                    parameter=code,
                    parameter_label=meta.longname,
                    unit=meta.unit,
                    mean=round(sum(vals) / len(vals), 3) if vals else None,
                    min_value=round(min(vals), 3) if vals else None,
                    max_value=round(max(vals), 3) if vals else None,
                    valid_points=len(vals),
                    missing_points=miss,
                )
            )

        return NasaPowerResult(
            region_bounds=bounds,
            start_date=start_date,
            end_date=end_date,
            community=community,
            grid_points_count=len(features),
            fill_value=fill_value,
            parameters_metadata=parameters_metadata,
            records=records,
            daily_summary=daily_summary,
            source_title=source_title,
        )
