"""Health check API route."""

from fastapi import APIRouter, Depends

from app.api.schemas.health import HealthResponse
from app.core.config import Settings, get_settings
from app.services.health_service import build_health_response

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Application health check")
def get_health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Return structured application health status without requiring external services."""
    return build_health_response(settings)
