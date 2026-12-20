"""Environmental weather and combined snapshot routes."""

from datetime import date

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_nasa_power_client, get_openaq_client
from app.api.schemas.environment import EnvironmentSnapshotResponse, WeatherResponse
from app.providers.nasa_power import DEFAULT_PARAMETERS, NasaPowerClient
from app.providers.openaq import OpenAQClient
from app.services.environment_service import (
    build_environment_snapshot,
    fetch_regional_weather,
)

router = APIRouter(prefix="/environment", tags=["environment"])


def _parse_parameters(raw: str | None) -> list[str]:
    if not raw or not raw.strip():
        return list(DEFAULT_PARAMETERS)
    return [part.strip().upper() for part in raw.split(",") if part.strip()]


@router.get(
    "/weather",
    response_model=WeatherResponse,
    summary="Fetch NASA POWER regional daily meteorological data",
)
def get_weather(
    start_date: date = Query(..., description="Inclusive start date (YYYY-MM-DD)."),
    end_date: date = Query(..., description="Inclusive end date (YYYY-MM-DD)."),
    lat_min: float = Query(..., ge=-90, le=90),
    lat_max: float = Query(..., ge=-90, le=90),
    lon_min: float = Query(..., ge=-180, le=180),
    lon_max: float = Query(..., ge=-180, le=180),
    parameters: str | None = Query(
        default=",".join(DEFAULT_PARAMETERS),
        description="Comma-separated NASA POWER parameter codes (e.g., T2M,RH2M,WS2M,PRECTOTCORR).",
    ),
    community: str = Query(
        default="RE",
        description="NASA POWER community code (RE, SB, or AG).",
    ),
    nasa_client: NasaPowerClient = Depends(get_nasa_power_client),
) -> WeatherResponse:
    """Return gridded regional daily meteorological data from NASA POWER."""
    return fetch_regional_weather(
        nasa_client,
        start_date=start_date,
        end_date=end_date,
        lat_min=lat_min,
        lat_max=lat_max,
        lon_min=lon_min,
        lon_max=lon_max,
        parameters=_parse_parameters(parameters),
        community=community,
    )


@router.get(
    "/snapshot",
    response_model=EnvironmentSnapshotResponse,
    summary="Get separated OpenAQ station observations and NASA POWER regional weather",
)
def get_environment_snapshot(
    location_id: int = Query(..., gt=0, description="OpenAQ v3 numeric location ID."),
    start_date: date | None = Query(default=None, description="Optional weather start date (YYYY-MM-DD)."),
    end_date: date | None = Query(default=None, description="Optional weather end date (YYYY-MM-DD)."),
    lat_min: float | None = Query(default=None, ge=-90, le=90),
    lat_max: float | None = Query(default=None, ge=-90, le=90),
    lon_min: float | None = Query(default=None, ge=-180, le=180),
    lon_max: float | None = Query(default=None, ge=-180, le=180),
    parameters: str | None = Query(
        default=",".join(DEFAULT_PARAMETERS),
        description="Comma-separated NASA POWER parameter codes.",
    ),
    community: str = Query(default="RE"),
    openaq_client: OpenAQClient = Depends(get_openaq_client),
    nasa_client: NasaPowerClient = Depends(get_nasa_power_client),
) -> EnvironmentSnapshotResponse:
    """Return OpenAQ station readings and NASA POWER regional weather side-by-side without mixing resolutions."""
    return build_environment_snapshot(
        openaq_client,
        nasa_client,
        location_id=location_id,
        start_date=start_date,
        end_date=end_date,
        lat_min=lat_min,
        lat_max=lat_max,
        lon_min=lon_min,
        lon_max=lon_max,
        parameters=_parse_parameters(parameters),
        community=community,
    )
