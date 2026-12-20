"""Sliding-window retention, freshness policy calculations, and status reporting."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.api.schemas.data_pipeline import (
    RetentionPolicySchema,
    WindowStatusResponse,
)
from app.core.config import Settings
from app.db.mongo import DatabaseUnavailableError, MongoManager
from app.repositories.environmental_data import EnvironmentalDataRepository

TTL_LIMITATION_NOTE = (
    "MongoDB TTL background deletion runs asynchronously (~every 60s) and is not instantaneous. "
    "All recent-data API queries also enforce observed_at_utc and expires_at_utc boundaries "
    "at read time so expired records are excluded immediately."
)


@dataclass(frozen=True)
class WindowBoundaries:
    evaluated_at_utc: datetime
    window_start_utc: datetime
    air_quality_freshness_cutoff_utc: datetime
    meteorology_freshness_cutoff_utc: datetime
    raw_expires_at_utc: datetime
    aggregate_expires_at_utc: datetime


def compute_window_boundaries(
    settings: Settings,
    *,
    now_utc: datetime | None = None,
) -> WindowBoundaries:
    """Compute exact UTC boundaries for the configured decaying sliding window."""
    ref = now_utc or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    else:
        ref = ref.astimezone(timezone.utc)

    return WindowBoundaries(
        evaluated_at_utc=ref,
        window_start_utc=ref - timedelta(hours=settings.raw_data_retention_hours),
        air_quality_freshness_cutoff_utc=ref
        - timedelta(hours=settings.data_freshness_hours),
        meteorology_freshness_cutoff_utc=ref
        - timedelta(hours=settings.meteorology_freshness_hours),
        raw_expires_at_utc=ref + timedelta(hours=settings.raw_data_retention_hours),
        aggregate_expires_at_utc=ref + timedelta(days=settings.aggregate_retention_days),
    )


def build_retention_policy(settings: Settings) -> RetentionPolicySchema:
    return RetentionPolicySchema(
        raw_data_retention_hours=settings.raw_data_retention_hours,
        data_freshness_hours=settings.data_freshness_hours,
        meteorology_freshness_hours=settings.meteorology_freshness_hours,
        aggregate_retention_days=settings.aggregate_retention_days,
        aggregation_interval_minutes=settings.aggregation_interval_minutes,
        max_ingestion_batch_size=settings.max_ingestion_batch_size,
        future_timestamp_skew_minutes=settings.future_timestamp_skew_minutes,
    )


def build_window_status(
    settings: Settings,
    mongo_manager: MongoManager,
    *,
    repository_override: EnvironmentalDataRepository | None = None,
    now_utc: datetime | None = None,
) -> WindowStatusResponse:
    """Return active sliding-window configuration, boundaries, and safe record counts."""
    bounds = compute_window_boundaries(settings, now_utc=now_utc)
    policy = build_retention_policy(settings)

    if repository_override is not None:
        repo = repository_override
        connected = True
        detail = f"Using repository for database '{mongo_manager.db_name}'."
    else:
        connected, detail, _latency = mongo_manager.ping()
        repo = (
            EnvironmentalDataRepository(mongo_manager.get_database())
            if connected
            else None
        )

    aq_counts = None
    met_counts = None
    aggregates_total = None
    last_run = None

    if repo is not None:
        try:
            aq_counts = repo.count_collection_window(
                data_classification="station_observation",
                now_utc=bounds.evaluated_at_utc,
                window_start_utc=bounds.window_start_utc,
                freshness_cutoff_utc=bounds.air_quality_freshness_cutoff_utc,
            )
            met_counts = repo.count_collection_window(
                data_classification="meteorological_observation",
                now_utc=bounds.evaluated_at_utc,
                window_start_utc=bounds.window_start_utc,
                freshness_cutoff_utc=bounds.meteorology_freshness_cutoff_utc,
            )
            aggregates_total = repo.count_aggregates()
            last_run = repo.get_latest_ingestion_run()
        except DatabaseUnavailableError as exc:
            connected = False
            detail = exc.message

    return WindowStatusResponse(
        evaluated_at_utc=bounds.evaluated_at_utc,
        window_start_utc=bounds.window_start_utc,
        air_quality_freshness_cutoff_utc=bounds.air_quality_freshness_cutoff_utc,
        meteorology_freshness_cutoff_utc=bounds.meteorology_freshness_cutoff_utc,
        policy=policy,
        ttl_note=TTL_LIMITATION_NOTE,
        database_connected=connected,
        database_detail=detail,
        air_quality_counts=aq_counts,
        meteorology_counts=met_counts,
        aggregates_total=aggregates_total,
        last_ingestion_run=last_run,
    )
