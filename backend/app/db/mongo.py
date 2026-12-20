"""MongoDB client lifecycle, connectivity checks, and idempotent index creation."""

import logging
import time
from typing import Any

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import PyMongoError

from app.core.config import Settings

logger = logging.getLogger(__name__)

RAW_AIR_QUALITY_COLLECTION = "raw_air_quality_observations"
RAW_METEOROLOGY_COLLECTION = "raw_meteorological_observations"
AGGREGATES_COLLECTION = "environmental_aggregates"
INGESTION_RUNS_COLLECTION = "ingestion_runs"


class DatabaseUnavailableError(RuntimeError):
    """Raised when MongoDB cannot be reached or rejects a database operation."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def ensure_indexes(db: Any) -> None:
    """Create all required MongoDB indexes idempotently across pipeline collections."""
    aq_coll = db[RAW_AIR_QUALITY_COLLECTION]
    aq_coll.create_index([("dedup_key", ASCENDING)], unique=True, name="uniq_aq_dedup_key")
    aq_coll.create_index(
        [("provider", ASCENDING), ("observed_at_utc", DESCENDING)],
        name="idx_aq_provider_observed",
    )
    aq_coll.create_index(
        [("location_id", ASCENDING), ("sensor_id", ASCENDING), ("observed_at_utc", DESCENDING)],
        name="idx_aq_location_sensor_observed",
    )
    aq_coll.create_index(
        [("parameter", ASCENDING), ("observed_at_utc", DESCENDING)],
        name="idx_aq_parameter_observed",
    )
    aq_coll.create_index(
        [("expires_at_utc", ASCENDING)],
        expireAfterSeconds=0,
        name="ttl_aq_expires_at",
    )

    met_coll = db[RAW_METEOROLOGY_COLLECTION]
    met_coll.create_index([("dedup_key", ASCENDING)], unique=True, name="uniq_met_dedup_key")
    met_coll.create_index(
        [("provider", ASCENDING), ("observed_at_utc", DESCENDING)],
        name="idx_met_provider_observed",
    )
    met_coll.create_index(
        [("spatial_id", ASCENDING), ("parameter", ASCENDING), ("observed_at_utc", DESCENDING)],
        name="idx_met_spatial_param_observed",
    )
    met_coll.create_index(
        [("expires_at_utc", ASCENDING)],
        expireAfterSeconds=0,
        name="ttl_met_expires_at",
    )

    agg_coll = db[AGGREGATES_COLLECTION]
    agg_coll.create_index(
        [("aggregate_key", ASCENDING)],
        unique=True,
        name="uniq_aggregate_key",
    )
    agg_coll.create_index(
        [
            ("data_classification", ASCENDING),
            ("spatial_id", ASCENDING),
            ("parameter", ASCENDING),
            ("bucket_start_utc", DESCENDING),
        ],
        name="idx_agg_class_spatial_param_bucket",
    )
    agg_coll.create_index(
        [("expires_at_utc", ASCENDING)],
        expireAfterSeconds=0,
        name="ttl_agg_expires_at",
    )

    runs_coll = db[INGESTION_RUNS_COLLECTION]
    runs_coll.create_index([("run_id", ASCENDING)], unique=True, name="uniq_ingestion_run_id")
    runs_coll.create_index([("started_at_utc", DESCENDING)], name="idx_ingestion_started_at")


class MongoManager:
    """Lazy MongoDB connection manager using PyMongo with safe error messages."""

    def __init__(self, settings: Settings) -> None:
        self._uri = settings.mongodb_uri
        self._db_name = settings.mongodb_db_name
        self._timeout_ms = settings.mongodb_server_selection_timeout_ms
        self._client: MongoClient | None = None
        self._indexes_ready = False

    @property
    def db_name(self) -> str:
        return self._db_name

    @property
    def indexes_ready(self) -> bool:
        return self._indexes_ready

    def _get_client(self) -> MongoClient:
        if self._client is None:
            self._client = MongoClient(
                self._uri,
                serverSelectionTimeoutMS=self._timeout_ms,
                tz_aware=True,
            )
        return self._client

    def get_database(self) -> Any:
        """Return the configured MongoDB database handle, ensuring indexes exist."""
        try:
            client = self._get_client()
            db = client[self._db_name]
            if not self._indexes_ready:
                client.admin.command("ping")
                ensure_indexes(db)
                self._indexes_ready = True
            return db
        except PyMongoError as exc:
            logger.warning("MongoDB unavailable: error=%s", type(exc).__name__)
            raise DatabaseUnavailableError(
                f"MongoDB database '{self._db_name}' is unavailable. "
                "Verify the MongoDB service is running and MONGODB_URI is reachable."
            ) from exc

    def ping(self) -> tuple[bool, str, float | None]:
        """Verify live MongoDB connectivity without exposing connection credentials."""
        start = time.monotonic()
        try:
            client = self._get_client()
            client.admin.command("ping")
            latency_ms = round((time.monotonic() - start) * 1000, 2)
            if not self._indexes_ready:
                ensure_indexes(client[self._db_name])
                self._indexes_ready = True
            return (
                True,
                f"Connected to MongoDB database '{self._db_name}'.",
                latency_ms,
            )
        except PyMongoError as exc:
            logger.warning("MongoDB ping failed: error=%s", type(exc).__name__)
            self._indexes_ready = False
            return (
                False,
                f"Unable to reach MongoDB database '{self._db_name}' ({type(exc).__name__}).",
                None,
            )

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None
            self._indexes_ready = False
