"""Service layer orchestrating OpenAQ v3 and NASA POWER provider adapters."""

from datetime import date, datetime, timedelta, timezone

from app.api.schemas.environment import (
    AirQualityObservationSchema,
    DailyParameterSummarySchema,
    EnvironmentSnapshotResponse,
    LocationCoordinates,
    LocationObservationsResponse,
    LocationSearchResponse,
    LocationSummarySchema,
    ProvidersStatusResponse,
    ProviderStatusEntry,
    SnapshotSectionStatus,
    WeatherParameterMetaSchema,
    WeatherRecordSchema,
    WeatherRegionBoundsSchema,
    WeatherResponse,
)
from app.core.config import Settings
from app.providers.exceptions import ProviderError
from app.providers.nasa_power import (
    DEFAULT_PARAMETERS,
    MIN_REGION_SPAN_DEG,
    NasaPowerClient,
    NasaPowerResult,
)
from app.providers.openaq import OpenAQClient, OpenAQLocation, OpenAQObservation


def build_providers_status(settings: Settings) -> ProvidersStatusResponse:
    """Return provider configuration state without making upstream HTTP requests."""
    return ProvidersStatusResponse(
        checked_at=datetime.now(timezone.utc),
        providers={
            "openaq": ProviderStatusEntry(
                name="openaq",
                display_name="OpenAQ API v3",
                state="configured" if settings.is_openaq_configured else "not_configured",
                requires_api_key=True,
                base_url=settings.openaq_base_url,
                data_kind="Ground-station air-quality observations",
                detail=(
                    "OPENAQ_API_KEY is configured on the backend."
                    if settings.is_openaq_configured
                    else "OPENAQ_API_KEY is missing or still set to a placeholder in backend/.env."
                ),
            ),
            "nasa_power": ProviderStatusEntry(
                name="nasa_power",
                display_name="NASA POWER",
                state="configured",
                requires_api_key=False,
                base_url=settings.nasa_power_base_url,
                data_kind="Gridded/regional daily meteorological data",
                detail="No API key required. Uses the configured regional daily endpoint.",
            ),
            "openweather": ProviderStatusEntry(
                name="openweather",
                display_name="OpenWeather",
                state="deferred",
                requires_api_key=True,
                base_url=None,
                data_kind="Deferred weather integration",
                detail="Not integrated in Increment 02 (NASA POWER provides meteorological data).",
            ),
            "groq": ProviderStatusEntry(
                name="groq",
                display_name="Groq LLM API",
                state="deferred",
                requires_api_key=True,
                base_url=None,
                data_kind="Deferred LLM explanation service",
                detail="Adapter deferred to explainability increment.",
            ),
        },
    )


def _to_location_schema(loc: OpenAQLocation) -> LocationSummarySchema:
    return LocationSummarySchema(
        location_id=loc.location_id,
        name=loc.name,
        locality=loc.locality,
        country_code=loc.country_code,
        country_name=loc.country_name,
        timezone=loc.timezone,
        coordinates=LocationCoordinates(
            latitude=loc.latitude,
            longitude=loc.longitude,
        ),
        provider_name=loc.provider_name,
        parameters=loc.parameters,
        first_updated=loc.first_updated,
        last_updated=loc.last_updated,
    )


def _to_observation_schema(obs: OpenAQObservation) -> AirQualityObservationSchema:
    return AirQualityObservationSchema(
        location_id=obs.location_id,
        sensor_id=obs.sensor_id,
        parameter=obs.parameter,
        display_name=obs.display_name,
        value=obs.value,
        unit=obs.unit,
        observed_at_utc=obs.observed_at_utc,
        observed_at_local=obs.observed_at_local,
        coordinates=LocationCoordinates(
            latitude=obs.latitude,
            longitude=obs.longitude,
        ),
    )


def _to_weather_response(result: NasaPowerResult) -> WeatherResponse:
    return WeatherResponse(
        source=result.source,
        source_title=result.source_title,
        temporal_resolution="daily",
        spatial_representation="gridded_regional",
        disclaimer=result.disclaimer,
        fetched_at=datetime.now(timezone.utc),
        start_date=result.start_date,
        end_date=result.end_date,
        community=result.community,
        region_bounds=WeatherRegionBoundsSchema(
            lat_min=result.region_bounds.lat_min,
            lat_max=result.region_bounds.lat_max,
            lon_min=result.region_bounds.lon_min,
            lon_max=result.region_bounds.lon_max,
        ),
        grid_points_count=result.grid_points_count,
        fill_value_sentinel=result.fill_value,
        parameters_metadata={
            code: WeatherParameterMetaSchema(
                code=meta.code,
                longname=meta.longname,
                unit=meta.unit,
            )
            for code, meta in result.parameters_metadata.items()
        },
        daily_summary=[
            DailyParameterSummarySchema(
                date=item.date,
                parameter=item.parameter,
                parameter_label=item.parameter_label,
                unit=item.unit,
                mean=item.mean,
                min_value=item.min_value,
                max_value=item.max_value,
                valid_points=item.valid_points,
                missing_points=item.missing_points,
            )
            for item in result.daily_summary
        ],
        records_count=len(result.records),
        records=[
            WeatherRecordSchema(
                date=rec.date,
                parameter=rec.parameter,
                parameter_label=rec.parameter_label,
                value=rec.value,
                is_missing=rec.is_missing,
                unit=rec.unit,
                latitude=rec.latitude,
                longitude=rec.longitude,
            )
            for rec in result.records
        ],
    )


def search_openaq_locations(
    client: OpenAQClient,
    *,
    query: str | None = None,
    iso: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    radius: int = 25000,
    limit: int = 20,
) -> LocationSearchResponse:
    results = client.search_locations(
        query=query,
        iso=iso,
        latitude=latitude,
        longitude=longitude,
        radius=radius,
        limit=limit,
    )
    schemas = [_to_location_schema(item) for item in results]
    return LocationSearchResponse(
        query=query.strip() if query and query.strip() else None,
        iso=iso.strip().upper() if iso and iso.strip() else None,
        count=len(schemas),
        results=schemas,
    )


def fetch_location_observations(
    client: OpenAQClient,
    location_id: int,
) -> LocationObservationsResponse:
    location, observations = client.get_location_observations(location_id)
    obs_schemas = [_to_observation_schema(item) for item in observations]
    return LocationObservationsResponse(
        fetched_at=datetime.now(timezone.utc),
        location=_to_location_schema(location),
        count=len(obs_schemas),
        observations=obs_schemas,
    )


def fetch_regional_weather(
    client: NasaPowerClient,
    *,
    start_date: date,
    end_date: date,
    lat_min: float,
    lat_max: float,
    lon_min: float,
    lon_max: float,
    parameters: list[str] | None = None,
    community: str = "RE",
) -> WeatherResponse:
    result = client.fetch_regional_daily(
        start_date=start_date,
        end_date=end_date,
        lat_min=lat_min,
        lat_max=lat_max,
        lon_min=lon_min,
        lon_max=lon_max,
        parameters=parameters or DEFAULT_PARAMETERS,
        community=community,
    )
    return _to_weather_response(result)


def _derive_bounds_from_point(lat: float, lon: float) -> tuple[float, float, float, float]:
    half = MIN_REGION_SPAN_DEG / 2.0
    lat_min = max(-90.0, round(lat - half, 4))
    lat_max = min(90.0, round(lat_min + MIN_REGION_SPAN_DEG, 4))
    if lat_max - lat_min < MIN_REGION_SPAN_DEG:
        lat_min = round(lat_max - MIN_REGION_SPAN_DEG, 4)

    lon_min = max(-180.0, round(lon - half, 4))
    lon_max = min(180.0, round(lon_min + MIN_REGION_SPAN_DEG, 4))
    if lon_max - lon_min < MIN_REGION_SPAN_DEG:
        lon_min = round(lon_max - MIN_REGION_SPAN_DEG, 4)

    return lat_min, lat_max, lon_min, lon_max


def build_environment_snapshot(
    openaq_client: OpenAQClient,
    nasa_client: NasaPowerClient,
    *,
    location_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
    lat_min: float | None = None,
    lat_max: float | None = None,
    lon_min: float | None = None,
    lon_max: float | None = None,
    parameters: list[str] | None = None,
    community: str = "RE",
) -> EnvironmentSnapshotResponse:
    """Fetch OpenAQ station readings and NASA POWER daily weather side-by-side.

    The two sources remain cleanly separated due to different spatial and temporal
    resolutions (latest ground-station point vs. daily regional grid).
    """
    aq_response: LocationObservationsResponse | None = None
    aq_status = SnapshotSectionStatus(status="unavailable")
    try:
        aq_response = fetch_location_observations(openaq_client, location_id)
        aq_status = SnapshotSectionStatus(status="ok")
    except ProviderError as exc:
        aq_status = SnapshotSectionStatus(status="error", error_message=exc.message)

    bounds_provided = all(
        val is not None for val in (lat_min, lat_max, lon_min, lon_max)
    )
    resolved_bounds: tuple[float, float, float, float] | None = None
    if bounds_provided:
        resolved_bounds = (
            float(lat_min),  # type: ignore[arg-type]
            float(lat_max),  # type: ignore[arg-type]
            float(lon_min),  # type: ignore[arg-type]
            float(lon_max),  # type: ignore[arg-type]
        )
    elif (
        aq_response is not None
        and aq_response.location.coordinates.latitude is not None
        and aq_response.location.coordinates.longitude is not None
    ):
        resolved_bounds = _derive_bounds_from_point(
            aq_response.location.coordinates.latitude,
            aq_response.location.coordinates.longitude,
        )

    today_utc = datetime.now(timezone.utc).date()
    resolved_end = end_date or (today_utc - timedelta(days=3))
    resolved_start = start_date or (resolved_end - timedelta(days=6))

    weather_response: WeatherResponse | None = None
    weather_status = SnapshotSectionStatus(
        status="unavailable",
        error_message="Provide explicit lat/lon bounds or select a station with coordinates.",
    )
    if resolved_bounds is not None:
        b_lat_min, b_lat_max, b_lon_min, b_lon_max = resolved_bounds
        try:
            weather_response = fetch_regional_weather(
                nasa_client,
                start_date=resolved_start,
                end_date=resolved_end,
                lat_min=b_lat_min,
                lat_max=b_lat_max,
                lon_min=b_lon_min,
                lon_max=b_lon_max,
                parameters=parameters,
                community=community,
            )
            weather_status = SnapshotSectionStatus(status="ok")
        except ProviderError as exc:
            weather_status = SnapshotSectionStatus(
                status="error",
                error_message=exc.message,
            )

    matching_dates: list[str] = []
    if aq_response is not None and weather_response is not None:
        aq_dates = {
            obs.observed_at_utc[:10]
            for obs in aq_response.observations
            if obs.observed_at_utc and len(obs.observed_at_utc) >= 10
        }
        weather_dates = {item.date for item in weather_response.daily_summary}
        matching_dates = sorted(aq_dates & weather_dates)

    if matching_dates:
        alignment_note = (
            "Records are kept separate because OpenAQ reports timestamped ground-station "
            "measurements while NASA POWER provides gridded daily regional values. "
            f"Exact calendar date overlap found for: {', '.join(matching_dates)}."
        )
    else:
        alignment_note = (
            "Records are kept separate because OpenAQ reports timestamped ground-station "
            "measurements while NASA POWER provides gridded daily regional values (typically "
            "lagging real time). No exact calendar date overlap exists in this snapshot."
        )

    return EnvironmentSnapshotResponse(
        generated_at=datetime.now(timezone.utc),
        air_quality_status=aq_status,
        air_quality=aq_response,
        meteorology_status=weather_status,
        meteorology=weather_response,
        matching_dates=matching_dates,
        alignment_note=alignment_note,
    )
