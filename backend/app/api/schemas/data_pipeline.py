"""Canonical Pydantic schemas for validation, persistence, sliding window, and aggregation."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

DataClassification = Literal["station_observation", "meteorological_observation"]
IngestionSource = Literal["openaq", "nasa_power", "both"]


class NormalizedObservation(BaseModel):
    """Canonical stored observation for OpenAQ station or NASA POWER gridded records."""

    record_id: str
    dedup_key: str
    provider: str
    data_classification: DataClassification
    location_id: int | None = None
    sensor_id: int | None = None
    spatial_id: str
    latitude: float | None = None
    longitude: float | None = None
    parameter: str
    display_name: str | None = None
    value: float
    unit: str | None = None
    original_value: float
    original_unit: str | None = None
    original_timestamp: str
    observed_at_utc: datetime
    retrieved_at_utc: datetime
    expires_at_utc: datetime
    is_stale: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class RejectedRecord(BaseModel):
    """Safe summary of a rejected observation (no secrets or raw auth headers)."""

    provider: str
    reason_code: str
    message: str
    parameter: str | None = None
    source_identifier: str | None = None


class ConflictRecord(BaseModel):
    """Summary of a duplicate identity with conflicting value or unit."""

    provider: str
    dedup_key: str
    parameter: str
    existing_value: float
    existing_unit: str | None = None
    incoming_value: float
    incoming_unit: str | None = None
    message: str


class AggregateRecord(BaseModel):
    """Compact idempotent time-bucket aggregate over validated raw observations."""

    aggregate_key: str
    provider: str
    data_classification: DataClassification
    spatial_id: str
    location_id: int | None = None
    parameter: str
    unit: str | None = None
    interval_minutes: int
    bucket_start_utc: datetime
    bucket_end_utc: datetime
    sample_count: int
    mean: float
    min_value: float
    max_value: float
    std_dev: float | None = None
    aggregation_method: str = "arithmetic_summary"
    computed_at_utc: datetime
    expires_at_utc: datetime


MAX_OPENAQ_LOCATIONS_PER_RUN = 10


class IngestionRequest(BaseModel):
    """Request body for POST /api/data/ingest (bounded, manual execution only)."""

    source: IngestionSource = "openaq"
    location_id: int | None = Field(default=None, gt=0)
    location_ids: list[int] | None = Field(
        default=None,
        description=(
            f"Optional list of OpenAQ v3 location IDs (max {MAX_OPENAQ_LOCATIONS_PER_RUN} "
            "per run). Can be used instead of or alongside location_id."
        ),
    )
    # NASA POWER regional daily options
    start_date: date | None = None
    end_date: date | None = None
    lat_min: float | None = Field(default=None, ge=-90, le=90)
    lat_max: float | None = Field(default=None, ge=-90, le=90)
    lon_min: float | None = Field(default=None, ge=-180, le=180)
    lon_max: float | None = Field(default=None, ge=-180, le=180)
    parameters: list[str] | None = None
    community: str = "RE"
    max_batch_size: int | None = Field(default=None, ge=1)
    compute_aggregates: bool = True

    def resolve_openaq_location_ids(self) -> list[int]:
        """Return deduplicated positive OpenAQ location IDs in request order."""
        ordered: list[int] = []
        seen: set[int] = set()
        for candidate in ([self.location_id] if self.location_id is not None else []) + (
            self.location_ids or []
        ):
            if candidate not in seen:
                seen.add(candidate)
                ordered.append(candidate)
        return ordered


class SourceIngestionResult(BaseModel):
    """Per-source counters and safe error reporting for one ingestion run."""

    source: str
    status: Literal["ok", "partial", "skipped", "provider_error", "database_error", "validation_error"]
    received: int = 0
    accepted: int = 0
    inserted: int = 0
    duplicate: int = 0
    conflict: int = 0
    rejected: int = 0
    aggregates_upserted: int = 0
    truncated: bool = False
    error_message: str | None = None
    location_ids_processed: list[int] = Field(default_factory=list)
    failed_locations: dict[str, str] = Field(default_factory=dict)
    rejection_reasons: list[RejectedRecord] = Field(default_factory=list)
    conflicts: list[ConflictRecord] = Field(default_factory=list)


class IngestionTotals(BaseModel):
    received: int = 0
    accepted: int = 0
    inserted: int = 0
    duplicate: int = 0
    conflict: int = 0
    rejected: int = 0
    aggregates_upserted: int = 0


class IngestionResponse(BaseModel):
    """Structured response for POST /api/data/ingest."""

    run_id: str
    status: Literal["ok", "partial", "failed"]
    started_at_utc: datetime
    completed_at_utc: datetime
    duration_ms: float
    max_batch_size: int
    openaq: SourceIngestionResult | None = None
    nasa_power: SourceIngestionResult | None = None
    totals: IngestionTotals


class RecentObservationsResponse(BaseModel):
    """Response for GET /api/data/recent enforcing the active sliding window."""

    generated_at_utc: datetime
    window_start_utc: datetime
    retention_hours: int
    freshness_hours: int
    include_stale: bool
    data_classification: DataClassification
    total_returned: int
    limit: int
    offset: int
    observations: list[NormalizedObservation]


class AggregatesResponse(BaseModel):
    """Response for GET /api/data/aggregates."""

    generated_at_utc: datetime
    total_returned: int
    limit: int
    offset: int
    aggregates: list[AggregateRecord]


class RetentionPolicySchema(BaseModel):
    raw_data_retention_hours: int
    data_freshness_hours: int
    meteorology_freshness_hours: int
    aggregate_retention_days: int
    aggregation_interval_minutes: int
    max_ingestion_batch_size: int
    future_timestamp_skew_minutes: int


class CollectionWindowCounts(BaseModel):
    total_stored: int
    in_window: int
    fresh: int
    stale_in_window: int
    expired_pending_ttl: int


class IngestionRunSummary(BaseModel):
    run_id: str
    status: str
    started_at_utc: datetime
    completed_at_utc: datetime
    providers: list[str] = Field(default_factory=list)
    per_source_status: dict[str, str] = Field(default_factory=dict)
    error_details: dict[str, str] = Field(default_factory=dict)
    totals: IngestionTotals


class IngestionStatusResponse(BaseModel):
    """Response for GET /api/data/ingestion/status."""

    checked_at_utc: datetime
    database_connected: bool
    database_detail: str
    last_ingestion_run: IngestionRunSummary | None = None
    recent_runs: list[IngestionRunSummary] = Field(default_factory=list)


class WindowStatusResponse(BaseModel):
    """Response for GET /api/data/window/status."""

    evaluated_at_utc: datetime
    window_start_utc: datetime
    air_quality_freshness_cutoff_utc: datetime
    meteorology_freshness_cutoff_utc: datetime
    policy: RetentionPolicySchema
    ttl_note: str
    database_connected: bool
    database_detail: str
    air_quality_counts: CollectionWindowCounts | None = None
    meteorology_counts: CollectionWindowCounts | None = None
    aggregates_total: int | None = None
    last_ingestion_run: IngestionRunSummary | None = None


class DatabaseHealthDetail(BaseModel):
    connected: bool
    database_name: str
    latency_ms: float | None = None
    indexes_ready: bool
    detail: str


class DataHealthResponse(BaseModel):
    """Response for GET /api/data/health reporting MongoDB and pipeline status."""

    status: Literal["ok", "degraded"]
    checked_at_utc: datetime
    database: DatabaseHealthDetail
    retention_hours: int
    aggregation_interval_minutes: int
    max_ingestion_batch_size: int
    last_ingestion_run: IngestionRunSummary | None = None
