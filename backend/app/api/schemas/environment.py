"""Pydantic schemas for provider status, OpenAQ locations/observations, and NASA POWER weather."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    """Consistent error envelope returned for provider and configuration failures."""

    error: str
    provider: str | None = None
    message: str


class ProviderStatusEntry(BaseModel):
    """Configuration status for a single external data or LLM provider."""

    name: str
    display_name: str
    state: Literal["configured", "not_configured", "deferred"]
    requires_api_key: bool
    base_url: str | None = None
    data_kind: str
    detail: str


class ProvidersStatusResponse(BaseModel):
    """Aggregate provider configuration summary (no upstream HTTP calls)."""

    checked_at: datetime
    providers: dict[str, ProviderStatusEntry]


class LocationCoordinates(BaseModel):
    latitude: float | None = None
    longitude: float | None = None


class LocationSummarySchema(BaseModel):
    """Normalized OpenAQ v3 monitoring location metadata."""

    location_id: int
    name: str
    locality: str | None = None
    country_code: str | None = None
    country_name: str | None = None
    timezone: str | None = None
    coordinates: LocationCoordinates
    provider_name: str | None = None
    parameters: list[str] = Field(default_factory=list)
    first_updated: str | None = None
    last_updated: str | None = None
    source: str = "OpenAQ API v3"
    data_type: Literal["station_observation"] = "station_observation"


class LocationSearchResponse(BaseModel):
    """Response for GET /api/locations/search."""

    source: str = "OpenAQ API v3"
    data_type: Literal["station_observation"] = "station_observation"
    query: str | None = None
    iso: str | None = None
    count: int
    results: list[LocationSummarySchema]


class AirQualityObservationSchema(BaseModel):
    """Single station pollutant reading from OpenAQ API v3."""

    location_id: int
    sensor_id: int
    parameter: str
    display_name: str
    value: float
    unit: str | None = None
    observed_at_utc: str | None = None
    observed_at_local: str | None = None
    coordinates: LocationCoordinates
    source: str = "OpenAQ API v3"
    data_type: Literal["station_observation"] = "station_observation"


class LocationObservationsResponse(BaseModel):
    """Response for GET /api/locations/{location_id}/observations."""

    source: str = "OpenAQ API v3"
    data_type: Literal["station_observation"] = "station_observation"
    fetched_at: datetime
    location: LocationSummarySchema
    count: int
    observations: list[AirQualityObservationSchema]


class WeatherRegionBoundsSchema(BaseModel):
    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float


class WeatherParameterMetaSchema(BaseModel):
    code: str
    longname: str
    unit: str | None = None


class WeatherRecordSchema(BaseModel):
    date: str
    parameter: str
    parameter_label: str
    value: float | None = None
    is_missing: bool
    unit: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    source: str = "NASA POWER"
    temporal_resolution: Literal["daily"] = "daily"
    spatial_representation: Literal["gridded_regional"] = "gridded_regional"


class DailyParameterSummarySchema(BaseModel):
    date: str
    parameter: str
    parameter_label: str
    unit: str | None = None
    mean: float | None = None
    min_value: float | None = None
    max_value: float | None = None
    valid_points: int
    missing_points: int


class WeatherResponse(BaseModel):
    """Response for GET /api/environment/weather."""

    source: str = "NASA POWER"
    source_title: str | None = None
    temporal_resolution: Literal["daily"] = "daily"
    spatial_representation: Literal["gridded_regional"] = "gridded_regional"
    disclaimer: str
    fetched_at: datetime
    start_date: str
    end_date: str
    community: str
    region_bounds: WeatherRegionBoundsSchema
    grid_points_count: int
    fill_value_sentinel: float
    parameters_metadata: dict[str, WeatherParameterMetaSchema]
    daily_summary: list[DailyParameterSummarySchema]
    records_count: int
    records: list[WeatherRecordSchema]


class SnapshotSectionStatus(BaseModel):
    status: Literal["ok", "error", "unavailable"]
    error_message: str | None = None


class EnvironmentSnapshotResponse(BaseModel):
    """Combined snapshot keeping station AQ and regional daily weather separate."""

    generated_at: datetime
    air_quality_status: SnapshotSectionStatus
    air_quality: LocationObservationsResponse | None = None
    meteorology_status: SnapshotSectionStatus
    meteorology: WeatherResponse | None = None
    matching_dates: list[str] = Field(default_factory=list)
    alignment_note: str
