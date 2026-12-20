"""Data pipeline routes: manual ingestion, recent sliding-window queries, aggregates, status, and health."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.dependencies import (
    get_environmental_repository,
    get_mongo_manager,
    get_nasa_power_client,
    get_openaq_client,
)
from app.api.schemas.data_pipeline import (
    AggregatesResponse,
    DatabaseHealthDetail,
    DataClassification,
    DataHealthResponse,
    IngestionRequest,
    IngestionResponse,
    IngestionStatusResponse,
    RecentObservationsResponse,
    WindowStatusResponse,
)
from app.core.config import Settings, get_settings
from app.db.mongo import DatabaseUnavailableError, MongoManager
from app.providers.nasa_power import NasaPowerClient
from app.providers.openaq import OpenAQClient
from app.repositories.environmental_data import EnvironmentalDataRepository
from app.services.data_ingestion import run_controlled_ingestion
from app.services.sliding_window import build_window_status, compute_window_boundaries

router = APIRouter(prefix="/data", tags=["data-pipeline"])


@router.post(
    "/ingest",
    response_model=IngestionResponse,
    summary="Trigger a bounded manual ingestion run",
)
def trigger_ingestion(
    payload: IngestionRequest,
    settings: Settings = Depends(get_settings),
    openaq_client: OpenAQClient = Depends(get_openaq_client),
    nasa_client: NasaPowerClient = Depends(get_nasa_power_client),
    repo: EnvironmentalDataRepository = Depends(get_environmental_repository),
) -> IngestionResponse:
    """Validate, deduplicate, persist, and aggregate records from OpenAQ and/or NASA POWER."""
    if (
        payload.max_batch_size is not None
        and payload.max_batch_size > settings.max_ingestion_batch_size
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                f"max_batch_size ({payload.max_batch_size}) exceeds configured limit "
                f"MAX_INGESTION_BATCH_SIZE ({settings.max_ingestion_batch_size})."
            ),
        )

    return run_controlled_ingestion(
        payload,
        settings=settings,
        openaq_client=openaq_client,
        nasa_client=nasa_client,
        repo=repo,
    )


@router.get(
    "/recent",
    response_model=RecentObservationsResponse,
    summary="Query recent valid observations within the sliding window",
)
def get_recent_observations(
    data_classification: DataClassification = Query(
        default="station_observation",
        description="station_observation (OpenAQ) or meteorological_observation (NASA POWER).",
    ),
    include_stale: bool = Query(
        default=False,
        description="Include observations older than freshness threshold but still inside retention window.",
    ),
    provider: str | None = Query(default=None),
    location_id: int | None = Query(default=None, gt=0),
    spatial_id: str | None = Query(default=None),
    parameter: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    settings: Settings = Depends(get_settings),
    repo: EnvironmentalDataRepository = Depends(get_environmental_repository),
) -> RecentObservationsResponse:
    """Return observations inside the active application sliding window (independent of TTL timing)."""
    bounds = compute_window_boundaries(settings)
    is_aq = data_classification == "station_observation"
    freshness_hours = (
        settings.data_freshness_hours if is_aq else settings.meteorology_freshness_hours
    )
    freshness_cutoff = (
        bounds.air_quality_freshness_cutoff_utc
        if is_aq
        else bounds.meteorology_freshness_cutoff_utc
    )

    observations = repo.query_recent_observations(
        data_classification=data_classification,
        now_utc=bounds.evaluated_at_utc,
        window_start_utc=bounds.window_start_utc,
        freshness_cutoff_utc=freshness_cutoff,
        include_stale=include_stale,
        provider=provider,
        location_id=location_id,
        spatial_id=spatial_id,
        parameter=parameter,
        limit=limit,
        offset=offset,
    )

    return RecentObservationsResponse(
        generated_at_utc=bounds.evaluated_at_utc,
        window_start_utc=bounds.window_start_utc,
        retention_hours=settings.raw_data_retention_hours,
        freshness_hours=freshness_hours,
        include_stale=include_stale,
        data_classification=data_classification,
        total_returned=len(observations),
        limit=limit,
        offset=offset,
        observations=observations,
    )


@router.get(
    "/aggregates",
    response_model=AggregatesResponse,
    summary="Retrieve compact time-bucket aggregates",
)
def get_aggregates(
    data_classification: DataClassification | None = Query(default=None),
    provider: str | None = Query(default=None),
    spatial_id: str | None = Query(default=None),
    location_id: int | None = Query(default=None, gt=0),
    parameter: str | None = Query(default=None),
    start_utc: datetime | None = Query(default=None),
    end_utc: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    repo: EnvironmentalDataRepository = Depends(get_environmental_repository),
) -> AggregatesResponse:
    """Query idempotent time-bucket aggregates separated by provider, class, and unit."""
    if start_utc and end_utc and start_utc > end_utc:
        raise HTTPException(
            status_code=400,
            detail="start_utc must be on or before end_utc.",
        )

    aggregates = repo.query_aggregates(
        data_classification=data_classification,
        provider=provider,
        spatial_id=spatial_id,
        location_id=location_id,
        parameter=parameter,
        start_utc=start_utc,
        end_utc=end_utc,
        limit=limit,
        offset=offset,
    )

    return AggregatesResponse(
        generated_at_utc=datetime.now(timezone.utc),
        total_returned=len(aggregates),
        limit=limit,
        offset=offset,
        aggregates=aggregates,
    )


@router.get(
    "/window/status",
    response_model=WindowStatusResponse,
    summary="Report sliding-window policy, boundaries, and record counts",
)
def get_window_status(
    settings: Settings = Depends(get_settings),
    mongo_manager: MongoManager = Depends(get_mongo_manager),
) -> WindowStatusResponse:
    """Return retention/freshness configuration and live collection counts when MongoDB is reachable."""
    return build_window_status(settings, mongo_manager)


@router.get(
    "/ingestion/status",
    response_model=IngestionStatusResponse,
    summary="Retrieve latest and recent ingestion run audit summaries",
)
def get_ingestion_status(
    limit: int = Query(default=10, ge=1, le=50),
    mongo_manager: MongoManager = Depends(get_mongo_manager),
) -> IngestionStatusResponse:
    """Return safe diagnostic history of manual ingestion runs without exposing secrets."""
    connected, detail, _latency = mongo_manager.ping()
    if not connected:
        return IngestionStatusResponse(
            checked_at_utc=datetime.now(timezone.utc),
            database_connected=False,
            database_detail=detail,
            last_ingestion_run=None,
            recent_runs=[],
        )

    repo = EnvironmentalDataRepository(mongo_manager.get_database())
    runs = repo.list_ingestion_runs(limit=limit)
    return IngestionStatusResponse(
        checked_at_utc=datetime.now(timezone.utc),
        database_connected=True,
        database_detail=detail,
        last_ingestion_run=runs[0] if runs else None,
        recent_runs=runs,
    )


@router.get(
    "/health",
    response_model=DataHealthResponse,
    summary="Report MongoDB connectivity and data-pipeline readiness",
)
def get_data_health(
    settings: Settings = Depends(get_settings),
    mongo_manager: MongoManager = Depends(get_mongo_manager),
) -> DataHealthResponse:
    """Verify MongoDB ping status separately from basic application liveness (/api/health)."""
    connected, detail, latency_ms = mongo_manager.ping()
    last_run = None
    if connected:
        try:
            repo = EnvironmentalDataRepository(mongo_manager.get_database())
            last_run = repo.get_latest_ingestion_run()
        except DatabaseUnavailableError:
            connected = False
            detail = f"Connected check succeeded, but failed reading ingestion metadata in '{mongo_manager.db_name}'."

    return DataHealthResponse(
        status="ok" if connected else "degraded",
        checked_at_utc=datetime.now(timezone.utc),
        database=DatabaseHealthDetail(
            connected=connected,
            database_name=mongo_manager.db_name,
            latency_ms=latency_ms,
            indexes_ready=mongo_manager.indexes_ready,
            detail=detail,
        ),
        retention_hours=settings.raw_data_retention_hours,
        aggregation_interval_minutes=settings.aggregation_interval_minutes,
        max_ingestion_batch_size=settings.max_ingestion_batch_size,
        last_ingestion_run=last_run,
    )
