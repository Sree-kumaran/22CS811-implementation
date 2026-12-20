"""FastAPI application entrypoint and factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import data_pipeline, datasets, environment, health, locations, providers
from app.api.schemas.environment import ErrorResponse
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.mongo import DatabaseUnavailableError
from app.providers.exceptions import ProviderError

logger = logging.getLogger(__name__)


def _build_lifespan(settings: Settings):
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "Starting %s v%s (env=%s, openaq_configured=%s, cors_origins=%s)",
            settings.app_name,
            settings.app_version,
            settings.app_env,
            settings.is_openaq_configured,
            settings.cors_origins,
        )
        yield
        logger.info("Shutting down %s", settings.app_name)

    return lifespan


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings if settings is not None else get_settings()
    configure_logging(resolved_settings.log_level)

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description=(
            "Backend API for real-time air-quality forecasting, "
            "pollution hotspot prediction, and evidence-grounded explanations."
        ),
        lifespan=_build_lifespan(resolved_settings),
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    @application.exception_handler(ProviderError)
    async def handle_provider_error(_request: Request, exc: ProviderError) -> JSONResponse:
        body = ErrorResponse(
            error=type(exc).__name__,
            provider=exc.provider,
            message=exc.message,
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @application.exception_handler(DatabaseUnavailableError)
    async def handle_database_error(
        _request: Request, exc: DatabaseUnavailableError
    ) -> JSONResponse:
        body = ErrorResponse(
            error=type(exc).__name__,
            provider="mongodb",
            message=exc.message,
        )
        return JSONResponse(status_code=503, content=body.model_dump())

    application.include_router(health.router, prefix="/api")
    application.include_router(providers.router, prefix="/api")
    application.include_router(locations.router, prefix="/api")
    application.include_router(environment.router, prefix="/api")
    application.include_router(data_pipeline.router, prefix="/api")
    application.include_router(datasets.router, prefix="/api")

    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: resolved_settings

    return application


app = create_app()
