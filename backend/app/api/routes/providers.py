"""Provider configuration and availability status route."""

from fastapi import APIRouter, Depends

from app.api.schemas.environment import ProvidersStatusResponse
from app.core.config import Settings, get_settings
from app.services.environment_service import build_providers_status

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get(
    "/status",
    response_model=ProvidersStatusResponse,
    summary="Provider configuration status",
)
def get_providers_status(
    settings: Settings = Depends(get_settings),
) -> ProvidersStatusResponse:
    """Return provider configuration state without making upstream requests or exposing secrets."""
    return build_providers_status(settings)
