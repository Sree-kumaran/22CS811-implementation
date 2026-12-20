"""FastAPI dependencies for external provider clients and MongoDB persistence."""

from functools import lru_cache

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.db.mongo import MongoManager
from app.providers.nasa_power import NasaPowerClient
from app.providers.openaq import OpenAQClient
from app.repositories.environmental_data import EnvironmentalDataRepository


def get_openaq_client(settings: Settings = Depends(get_settings)) -> OpenAQClient:
    """Return an OpenAQ v3 client configured from runtime settings."""
    return OpenAQClient(settings=settings)


def get_nasa_power_client(
    settings: Settings = Depends(get_settings),
) -> NasaPowerClient:
    """Return a NASA POWER client configured from runtime settings."""
    return NasaPowerClient(settings=settings)


@lru_cache(maxsize=1)
def _default_mongo_manager() -> MongoManager:
    return MongoManager(settings=get_settings())


def get_mongo_manager(settings: Settings = Depends(get_settings)) -> MongoManager:
    """Return a lazy MongoManager bound to runtime settings."""
    default_settings = get_settings()
    if settings is default_settings:
        return _default_mongo_manager()
    return MongoManager(settings=settings)


def get_environmental_repository(
    mongo_manager: MongoManager = Depends(get_mongo_manager),
) -> EnvironmentalDataRepository:
    """Return a repository backed by a verified MongoDB database handle."""
    db = mongo_manager.get_database()
    return EnvironmentalDataRepository(db)
