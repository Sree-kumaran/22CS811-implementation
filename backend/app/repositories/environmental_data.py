"""MongoDB repository for raw observations, aggregates, and ingestion-run audits."""

from datetime import datetime, timezone
import logging
from typing import Any, Literal

from pymongo import DESCENDING
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.api.schemas.data_pipeline import (
    AggregateRecord,
    CollectionWindowCounts,
    ConflictRecord,
    DataClassification,
    IngestionRunSummary,
    NormalizedObservation,
)
from app.db.mongo import (
    AGGREGATES_COLLECTION,
    INGESTION_RUNS_COLLECTION,
    RAW_AIR_QUALITY_COLLECTION,
    RAW_METEOROLOGY_COLLECTION,
    DatabaseUnavailableError,
)

logger = logging.getLogger(__name__)

InsertOutcome = Literal["inserted", "duplicate", "conflict"]


def _collection_for_classification(classification: DataClassification) -> str:
    if classification == "station_observation":
        return RAW_AIR_QUALITY_COLLECTION
    return RAW_METEOROLOGY_COLLECTION


def _ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _strip_mongo_id(doc: dict[str, Any]) -> dict[str, Any]:
    cleaned = {k: v for k, v in doc.items() if k != "_id"}
    for field in ("observed_at_utc", "retrieved_at_utc", "expires_at_utc", "bucket_start_utc", "bucket_end_utc", "computed_at_utc", "started_at_utc", "completed_at_utc"):
        if field in cleaned and isinstance(cleaned[field], datetime):
            cleaned[field] = _ensure_utc(cleaned[field])
    return cleaned


class EnvironmentalDataRepository:
    """Repository encapsulating deduplicated persistence, window queries, and aggregates."""

    def __init__(self, database: Any) -> None:
        self._db = database

    def insert_observation(
        self, observation: NormalizedObservation
    ) -> tuple[InsertOutcome, ConflictRecord | None]:
        """Insert a normalized observation enforcing deduplication and conflict preservation.

        Conflict policy:
        - Same dedup_key with identical value & unit -> duplicate (ignored).
        - Same dedup_key with different value or unit -> conflict (existing record
          preserved untouched, conflict returned for audit reporting).
        """
        coll_name = _collection_for_classification(observation.data_classification)
        collection = self._db[coll_name]
        doc = observation.model_dump()

        try:
            collection.insert_one(doc)
            return "inserted", None
        except DuplicateKeyError:
            try:
                existing = collection.find_one({"dedup_key": observation.dedup_key})
            except PyMongoError as exc:
                raise DatabaseUnavailableError(
                    "Failed to inspect existing record during deduplication check."
                ) from exc

            if existing is None:
                return "duplicate", None

            existing_val = existing.get("value")
            existing_unit = existing.get("unit")
            if existing_val == observation.value and existing_unit == observation.unit:
                return "duplicate", None

            conflict = ConflictRecord(
                provider=observation.provider,
                dedup_key=observation.dedup_key,
                parameter=observation.parameter,
                existing_value=float(existing_val),
                existing_unit=existing_unit,
                incoming_value=observation.value,
                incoming_unit=observation.unit,
                message=(
                    "Existing record preserved; incoming reading shares the same identity "
                    "key with a different value or unit."
                ),
            )
            return "conflict", conflict
        except PyMongoError as exc:
            logger.warning("MongoDB insert failed: collection=%s error=%s", coll_name, type(exc).__name__)
            raise DatabaseUnavailableError(
                f"Failed to persist observation in MongoDB ({type(exc).__name__})."
            ) from exc

    def query_recent_observations(
        self,
        *,
        data_classification: DataClassification,
        now_utc: datetime,
        window_start_utc: datetime,
        freshness_cutoff_utc: datetime,
        include_stale: bool = False,
        provider: str | None = None,
        location_id: int | None = None,
        spatial_id: str | None = None,
        parameter: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[NormalizedObservation]:
        """Return observations strictly within the application sliding window.

        Always enforces `observed_at_utc >= window_start_utc` and `expires_at_utc > now_utc`
        independently of MongoDB's asynchronous TTL background deletion.
        """
        coll_name = _collection_for_classification(data_classification)
        collection = self._db[coll_name]

        lower_bound = window_start_utc if include_stale else max(window_start_utc, freshness_cutoff_utc)
        query: dict[str, Any] = {
            "observed_at_utc": {"$gte": lower_bound},
            "expires_at_utc": {"$gt": now_utc},
        }
        if provider:
            query["provider"] = provider.strip().lower()
        if location_id is not None:
            query["location_id"] = location_id
        if spatial_id:
            query["spatial_id"] = spatial_id
        if parameter:
            query["parameter"] = parameter.strip().lower() if data_classification == "station_observation" else parameter.strip().upper()

        try:
            cursor = (
                collection.find(query)
                .sort("observed_at_utc", DESCENDING)
                .skip(offset)
                .limit(limit)
            )
            results: list[NormalizedObservation] = []
            for raw_doc in cursor:
                cleaned = _strip_mongo_id(raw_doc)
                obs_dt = cleaned.get("observed_at_utc")
                cleaned["is_stale"] = bool(obs_dt and obs_dt < freshness_cutoff_utc)
                results.append(NormalizedObservation(**cleaned))
            return results
        except PyMongoError as exc:
            raise DatabaseUnavailableError(
                f"Failed to query recent observations from MongoDB ({type(exc).__name__})."
            ) from exc

    def query_observations_in_range(
        self,
        *,
        data_classification: DataClassification,
        range_start_utc: datetime,
        range_end_utc: datetime,
        now_utc: datetime,
        provider: str | None = None,
        spatial_ids: set[str] | None = None,
    ) -> list[NormalizedObservation]:
        """Fetch deduplicated non-expired raw records for idempotent bucket aggregation."""
        coll_name = _collection_for_classification(data_classification)
        collection = self._db[coll_name]

        query: dict[str, Any] = {
            "observed_at_utc": {"$gte": range_start_utc, "$lt": range_end_utc},
            "expires_at_utc": {"$gt": now_utc},
        }
        if provider:
            query["provider"] = provider.strip().lower()
        if spatial_ids:
            query["spatial_id"] = {"$in": list(spatial_ids)}

        try:
            docs = collection.find(query)
            return [NormalizedObservation(**_strip_mongo_id(d)) for d in docs]
        except PyMongoError as exc:
            raise DatabaseUnavailableError(
                f"Failed to load observations for aggregation ({type(exc).__name__})."
            ) from exc

    def upsert_aggregate(self, aggregate: AggregateRecord) -> None:
        """Idempotently store or recompute a time-bucket aggregate keyed by aggregate_key."""
        collection = self._db[AGGREGATES_COLLECTION]
        try:
            collection.replace_one(
                {"aggregate_key": aggregate.aggregate_key},
                aggregate.model_dump(),
                upsert=True,
            )
        except PyMongoError as exc:
            raise DatabaseUnavailableError(
                f"Failed to persist aggregate record ({type(exc).__name__})."
            ) from exc

    def query_aggregates(
        self,
        *,
        data_classification: DataClassification | None = None,
        provider: str | None = None,
        spatial_id: str | None = None,
        location_id: int | None = None,
        parameter: str | None = None,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[AggregateRecord]:
        collection = self._db[AGGREGATES_COLLECTION]
        query: dict[str, Any] = {}
        if data_classification:
            query["data_classification"] = data_classification
        if provider:
            query["provider"] = provider.strip().lower()
        if spatial_id:
            query["spatial_id"] = spatial_id
        if location_id is not None:
            query["location_id"] = location_id
        if parameter:
            query["parameter"] = (
                parameter.strip().lower()
                if data_classification == "station_observation"
                else parameter.strip().upper()
                if data_classification == "meteorological_observation"
                else parameter.strip()
            )
        if start_utc or end_utc:
            bucket_filter: dict[str, datetime] = {}
            if start_utc:
                bucket_filter["$gte"] = start_utc
            if end_utc:
                bucket_filter["$lte"] = end_utc
            query["bucket_start_utc"] = bucket_filter

        try:
            cursor = (
                collection.find(query)
                .sort("bucket_start_utc", DESCENDING)
                .skip(offset)
                .limit(limit)
            )
            return [AggregateRecord(**_strip_mongo_id(doc)) for doc in cursor]
        except PyMongoError as exc:
            raise DatabaseUnavailableError(
                f"Failed to query aggregate records ({type(exc).__name__})."
            ) from exc

    def count_collection_window(
        self,
        *,
        data_classification: DataClassification,
        now_utc: datetime,
        window_start_utc: datetime,
        freshness_cutoff_utc: datetime,
    ) -> CollectionWindowCounts:
        """Compute accurate window counts separating fresh, stale, and TTL-pending expired docs."""
        coll_name = _collection_for_classification(data_classification)
        collection = self._db[coll_name]
        try:
            total_stored = collection.count_documents({})
            in_window = collection.count_documents(
                {
                    "observed_at_utc": {"$gte": window_start_utc},
                    "expires_at_utc": {"$gt": now_utc},
                }
            )
            fresh = collection.count_documents(
                {
                    "observed_at_utc": {"$gte": max(window_start_utc, freshness_cutoff_utc)},
                    "expires_at_utc": {"$gt": now_utc},
                }
            )
            expired_pending_ttl = collection.count_documents(
                {
                    "$or": [
                        {"expires_at_utc": {"$lte": now_utc}},
                        {"observed_at_utc": {"$lt": window_start_utc}},
                    ]
                }
            )
            return CollectionWindowCounts(
                total_stored=total_stored,
                in_window=in_window,
                fresh=fresh,
                stale_in_window=max(in_window - fresh, 0),
                expired_pending_ttl=expired_pending_ttl,
            )
        except PyMongoError as exc:
            raise DatabaseUnavailableError(
                f"Failed to count window records ({type(exc).__name__})."
            ) from exc

    def count_aggregates(self) -> int:
        try:
            return self._db[AGGREGATES_COLLECTION].count_documents({})
        except PyMongoError as exc:
            raise DatabaseUnavailableError(
                f"Failed to count aggregate records ({type(exc).__name__})."
            ) from exc

    def record_ingestion_run(self, summary: IngestionRunSummary) -> None:
        collection = self._db[INGESTION_RUNS_COLLECTION]
        try:
            collection.replace_one(
                {"run_id": summary.run_id},
                summary.model_dump(),
                upsert=True,
            )
        except PyMongoError as exc:
            logger.warning("Failed to audit ingestion run: error=%s", type(exc).__name__)

    def get_latest_ingestion_run(self) -> IngestionRunSummary | None:
        runs = self.list_ingestion_runs(limit=1)
        return runs[0] if runs else None

    def list_ingestion_runs(self, *, limit: int = 10) -> list[IngestionRunSummary]:
        collection = self._db[INGESTION_RUNS_COLLECTION]
        try:
            cursor = collection.find({}).sort("started_at_utc", DESCENDING).limit(limit)
            return [IngestionRunSummary(**_strip_mongo_id(doc)) for doc in cursor]
        except PyMongoError as exc:
            raise DatabaseUnavailableError(
                f"Failed to load ingestion run history ({type(exc).__name__})."
            ) from exc
