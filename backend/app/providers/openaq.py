"""OpenAQ API v3 provider adapter for ground-station air-quality observations."""

from dataclasses import dataclass, field
import logging
import time
from typing import Any

import httpx

from app.core.config import Settings
from app.providers.exceptions import (
    ProviderConfigError,
    ProviderNotFoundError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUpstreamError,
)

logger = logging.getLogger(__name__)

OPENAQ_SOURCE_NAME = "OpenAQ API v3"
OPENAQ_DATA_TYPE = "station_observation"


@dataclass(frozen=True)
class OpenAQSensorInfo:
    sensor_id: int
    parameter: str
    display_name: str
    unit: str | None


@dataclass(frozen=True)
class OpenAQLocation:
    location_id: int
    name: str
    locality: str | None
    country_code: str | None
    country_name: str | None
    timezone: str | None
    latitude: float | None
    longitude: float | None
    provider_name: str | None
    first_updated: str | None
    last_updated: str | None
    parameters: list[str] = field(default_factory=list)
    sensors: dict[int, OpenAQSensorInfo] = field(default_factory=dict)


@dataclass(frozen=True)
class OpenAQObservation:
    location_id: int
    sensor_id: int
    parameter: str
    display_name: str
    value: float
    unit: str | None
    observed_at_utc: str | None
    observed_at_local: str | None
    latitude: float | None
    longitude: float | None
    source: str = OPENAQ_SOURCE_NAME
    data_type: str = OPENAQ_DATA_TYPE


def _extract_datetime_str(dt_obj: object, key: str) -> str | None:
    if isinstance(dt_obj, dict):
        val = dt_obj.get(key)
        return str(val) if val else None
    return None


def _parse_location(raw: dict[str, Any]) -> OpenAQLocation | None:
    raw_id = raw.get("id")
    if not isinstance(raw_id, int):
        return None

    coords = raw.get("coordinates") if isinstance(raw.get("coordinates"), dict) else {}
    country = raw.get("country") if isinstance(raw.get("country"), dict) else {}
    provider = raw.get("provider") if isinstance(raw.get("provider"), dict) else {}

    sensors: dict[int, OpenAQSensorInfo] = {}
    parameter_names: list[str] = []
    seen_params: set[str] = set()

    raw_sensors = raw.get("sensors")
    if isinstance(raw_sensors, list):
        for entry in raw_sensors:
            if not isinstance(entry, dict):
                continue
            sensor_id = entry.get("id")
            param = entry.get("parameter")
            if not isinstance(sensor_id, int) or not isinstance(param, dict):
                continue
            param_name = str(param.get("name") or "").strip()
            if not param_name:
                continue
            display_name = str(param.get("displayName") or param_name).strip()
            unit_raw = param.get("units")
            unit = str(unit_raw).strip() if unit_raw is not None and str(unit_raw).strip() else None

            sensors[sensor_id] = OpenAQSensorInfo(
                sensor_id=sensor_id,
                parameter=param_name,
                display_name=display_name,
                unit=unit,
            )
            if param_name not in seen_params:
                seen_params.add(param_name)
                parameter_names.append(param_name)

    lat = coords.get("latitude")
    lon = coords.get("longitude")

    return OpenAQLocation(
        location_id=raw_id,
        name=str(raw.get("name") or f"Station {raw_id}").strip(),
        locality=str(raw["locality"]).strip() if raw.get("locality") else None,
        country_code=str(country["code"]).strip() if country.get("code") else None,
        country_name=str(country["name"]).strip() if country.get("name") else None,
        timezone=str(raw["timezone"]).strip() if raw.get("timezone") else None,
        latitude=float(lat) if isinstance(lat, (int, float)) else None,
        longitude=float(lon) if isinstance(lon, (int, float)) else None,
        provider_name=str(provider["name"]).strip() if provider.get("name") else None,
        first_updated=_extract_datetime_str(raw.get("datetimeFirst"), "utc"),
        last_updated=_extract_datetime_str(raw.get("datetimeLast"), "utc"),
        parameters=parameter_names,
        sensors=sensors,
    )


class OpenAQClient:
    """HTTP client wrapper for OpenAQ API v3 using X-API-Key authentication."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._base_url = settings.openaq_base_url.rstrip("/")
        self._api_key = settings.openaq_api_key
        self._timeout = httpx.Timeout(
            connect=settings.external_connect_timeout_seconds,
            read=settings.external_read_timeout_seconds,
            write=settings.external_connect_timeout_seconds,
            pool=settings.external_connect_timeout_seconds,
        )
        self._http_client = http_client

    def _require_api_key(self) -> str:
        if self._api_key is None:
            raise ProviderConfigError(
                provider="openaq",
                message=(
                    "OPENAQ_API_KEY is not configured. Set a valid OpenAQ API key "
                    "in backend/.env and restart the backend server."
                ),
            )
        return self._api_key.get_secret_value()

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        api_key = self._require_api_key()
        url = f"{self._base_url}{path}"
        headers = {
            "X-API-Key": api_key,
            "Accept": "application/json",
        }

        start = time.monotonic()
        try:
            if self._http_client is not None:
                response = self._http_client.get(
                    url, params=params, headers=headers, timeout=self._timeout
                )
            else:
                with httpx.Client(timeout=self._timeout) as client:
                    response = client.get(url, params=params, headers=headers)
        except httpx.TimeoutException as exc:
            logger.warning("OpenAQ request timed out: path=%s", path)
            raise ProviderTimeoutError(
                provider="openaq",
                message="OpenAQ API request timed out. Please retry shortly.",
            ) from exc
        except httpx.RequestError as exc:
            logger.warning("OpenAQ network error: path=%s error=%s", path, type(exc).__name__)
            raise ProviderUpstreamError(
                provider="openaq",
                message="Unable to connect to OpenAQ API due to a network error.",
            ) from exc

        elapsed_ms = (time.monotonic() - start) * 1000
        logger.info(
            "OpenAQ request completed: path=%s status=%d elapsed_ms=%.0f",
            path,
            response.status_code,
            elapsed_ms,
        )

        if response.status_code == 404:
            raise ProviderNotFoundError(
                provider="openaq",
                message="Requested OpenAQ location was not found.",
            )
        if response.status_code in (401, 403):
            raise ProviderUpstreamError(
                provider="openaq",
                message=(
                    "OpenAQ API rejected authentication. Verify OPENAQ_API_KEY "
                    "in backend/.env."
                ),
            )
        if response.status_code == 429:
            raise ProviderRateLimitError(
                provider="openaq",
                message="OpenAQ API rate limit reached. Please wait before retrying.",
            )
        if response.status_code >= 400:
            raise ProviderUpstreamError(
                provider="openaq",
                message=f"OpenAQ API returned an upstream HTTP {response.status_code} error.",
            )

        try:
            payload = response.json()
        except ValueError as exc:
            logger.warning("OpenAQ returned invalid JSON: path=%s", path)
            raise ProviderUpstreamError(
                provider="openaq",
                message="OpenAQ API returned malformed JSON.",
            ) from exc

        if not isinstance(payload, dict):
            raise ProviderUpstreamError(
                provider="openaq",
                message="OpenAQ API returned an unexpected response structure.",
            )
        return payload

    def search_locations(
        self,
        *,
        query: str | None = None,
        iso: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        radius: int = 25000,
        limit: int = 20,
    ) -> list[OpenAQLocation]:
        """Search air-quality monitoring stations via OpenAQ v3 /locations."""
        cleaned_query = query.strip().lower() if query and query.strip() else None
        fetch_limit = min(max(limit, 1), 100)
        if cleaned_query:
            fetch_limit = max(fetch_limit, 100)

        params: dict[str, Any] = {"limit": fetch_limit}
        if iso and iso.strip():
            params["iso"] = iso.strip().upper()
        if latitude is not None and longitude is not None:
            params["coordinates"] = f"{latitude},{longitude}"
            params["radius"] = min(max(radius, 1000), 25000)

        payload = self._get_json("/locations", params=params)
        results = payload.get("results")
        if not isinstance(results, list):
            return []

        locations: list[OpenAQLocation] = []
        for raw in results:
            if not isinstance(raw, dict):
                continue
            parsed = _parse_location(raw)
            if parsed is None:
                continue
            if cleaned_query:
                haystack = " ".join(
                    part
                    for part in (
                        parsed.name,
                        parsed.locality,
                        parsed.country_name,
                        parsed.country_code,
                    )
                    if part
                ).lower()
                if cleaned_query not in haystack:
                    continue
            locations.append(parsed)
            if len(locations) >= limit:
                break

        return locations

    def get_location(self, location_id: int) -> OpenAQLocation:
        """Fetch station metadata and sensor parameter definitions for one location."""
        payload = self._get_json(f"/locations/{location_id}")
        results = payload.get("results")
        if not isinstance(results, list) or not results or not isinstance(results[0], dict):
            raise ProviderNotFoundError(
                provider="openaq",
                message=f"OpenAQ location {location_id} was not found.",
            )
        parsed = _parse_location(results[0])
        if parsed is None:
            raise ProviderUpstreamError(
                provider="openaq",
                message="OpenAQ returned invalid station metadata.",
            )
        return parsed

    def get_location_observations(
        self, location_id: int
    ) -> tuple[OpenAQLocation, list[OpenAQObservation]]:
        """Retrieve latest station-level pollutant observations with metadata and units."""
        location = self.get_location(location_id)
        payload = self._get_json(f"/locations/{location_id}/latest")
        results = payload.get("results")
        if not isinstance(results, list):
            return location, []

        observations: list[OpenAQObservation] = []
        for entry in results:
            if not isinstance(entry, dict):
                continue
            raw_value = entry.get("value")
            if not isinstance(raw_value, (int, float)) or isinstance(raw_value, bool):
                continue

            sensor_id = entry.get("sensorsId")
            sensor_info = (
                location.sensors.get(sensor_id)
                if isinstance(sensor_id, int)
                else None
            )
            coords = (
                entry.get("coordinates")
                if isinstance(entry.get("coordinates"), dict)
                else {}
            )
            lat = coords.get("latitude")
            lon = coords.get("longitude")

            observations.append(
                OpenAQObservation(
                    location_id=location.location_id,
                    sensor_id=sensor_id if isinstance(sensor_id, int) else -1,
                    parameter=sensor_info.parameter if sensor_info else f"sensor_{sensor_id}",
                    display_name=sensor_info.display_name if sensor_info else f"Sensor {sensor_id}",
                    value=float(raw_value),
                    unit=sensor_info.unit if sensor_info else None,
                    observed_at_utc=_extract_datetime_str(entry.get("datetime"), "utc"),
                    observed_at_local=_extract_datetime_str(entry.get("datetime"), "local"),
                    latitude=(
                        float(lat)
                        if isinstance(lat, (int, float))
                        else location.latitude
                    ),
                    longitude=(
                        float(lon)
                        if isinstance(lon, (int, float))
                        else location.longitude
                    ),
                )
            )

        return location, observations
