"""FastAPI dependencies for external provider clients."""

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.providers.nasa_power import NasaPowerClient
from app.providers.openaq import OpenAQClient


def get_openaq_client(settings: Settings = Depends(get_settings)) -> OpenAQClient:
    """Return an OpenAQ v3 client configured from runtime settings."""
    return OpenAQClient(settings=settings)


def get_nasa_power_client(
    settings: Settings = Depends(get_settings),
) -> NasaPowerClient:
    """Return a NASA POWER client configured from runtime settings."""
    return NasaPowerClient(settings=settings)
