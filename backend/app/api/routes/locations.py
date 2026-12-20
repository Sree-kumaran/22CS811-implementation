"""OpenAQ air-quality location search and observation routes."""

from fastapi import APIRouter, Depends, Path, Query

from app.api.dependencies import get_openaq_client
from app.api.schemas.environment import (
    LocationObservationsResponse,
    LocationSearchResponse,
)
from app.providers.exceptions import ProviderValidationError
from app.providers.openaq import OpenAQClient
from app.services.environment_service import (
    fetch_location_observations,
    search_openaq_locations,
)

router = APIRouter(prefix="/locations", tags=["locations"])


@router.get(
    "/search",
    response_model=LocationSearchResponse,
    summary="Search OpenAQ monitoring locations",
)
def search_locations(
    query: str | None = Query(
        default=None,
        max_length=100,
        description="Optional case-insensitive filter matching station name, locality, or country.",
    ),
    iso: str | None = Query(
        default=None,
        min_length=2,
        max_length=2,
        description="Optional 2-letter ISO country code (e.g., IN, US).",
    ),
    latitude: float | None = Query(default=None, ge=-90, le=90),
    longitude: float | None = Query(default=None, ge=-180, le=180),
    radius: int = Query(
        default=25000,
        ge=1000,
        le=25000,
        description="Search radius in meters when coordinates are provided (max 25,000).",
    ),
    limit: int = Query(default=20, ge=1, le=50),
    openaq_client: OpenAQClient = Depends(get_openaq_client),
) -> LocationSearchResponse:
    """Search OpenAQ v3 air-quality monitoring stations."""
    if (latitude is None) != (longitude is None):
        raise ProviderValidationError(
            provider="openaq",
            message="Provide both latitude and longitude together when filtering by coordinates.",
        )

    return search_openaq_locations(
        openaq_client,
        query=query,
        iso=iso,
        latitude=latitude,
        longitude=longitude,
        radius=radius,
        limit=limit,
    )


@router.get(
    "/{location_id}/observations",
    response_model=LocationObservationsResponse,
    summary="Get latest observations for an OpenAQ location",
)
def get_location_observations(
    location_id: int = Path(..., gt=0, description="OpenAQ v3 numeric location ID."),
    openaq_client: OpenAQClient = Depends(get_openaq_client),
) -> LocationObservationsResponse:
    """Return latest station-level pollutant observations from OpenAQ API v3."""
    return fetch_location_observations(openaq_client, location_id)
