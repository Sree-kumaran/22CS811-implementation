"""Service logic for reporting application health."""

from datetime import datetime, timezone

from app.api.schemas.health import HealthResponse, IntegrationStatus
from app.core.config import Settings


def build_health_response(settings: Settings) -> HealthResponse:
    """Construct the structured health response from current settings.

    Intentionally does not open a MongoDB connection or call upstream APIs so
    health checks remain fast and work even when external services are offline.
    """
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        timestamp=datetime.now(timezone.utc),
        database=IntegrationStatus(
            state="not_integrated",
            detail=(
                f"Configured for database '{settings.mongodb_db_name}'; "
                "use GET /api/data/health for live MongoDB connectivity checks."
            ),
        ),
        external_providers={
            "openaq": IntegrationStatus(
                state="configured" if settings.is_openaq_configured else "not_configured",
                detail=(
                    "OpenAQ API v3 adapter integrated; key configured on backend."
                    if settings.is_openaq_configured
                    else "OpenAQ API v3 adapter integrated; set OPENAQ_API_KEY in backend/.env."
                ),
            ),
            "nasa_power": IntegrationStatus(
                state="configured",
                detail="NASA POWER regional daily adapter integrated (no API key required).",
            ),
            "openweather": IntegrationStatus(
                state=(
                    "configured"
                    if settings.is_openweather_configured
                    else "not_configured"
                ),
                detail="Adapter deferred to a later increment.",
            ),
            "groq": IntegrationStatus(
                state="configured" if settings.is_groq_configured else "not_configured",
                detail="LLM explanation adapter deferred to explainability increment.",
            ),
        },
    )
