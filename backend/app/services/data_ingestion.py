"""Controlled, manual, bounded data ingestion orchestrating existing providers."""

from datetime import datetime, timedelta, timezone
import logging
import time
from uuid import uuid4

from app.api.schemas.data_pipeline import (
    MAX_OPENAQ_LOCATIONS_PER_RUN,
    ConflictRecord,
    DataClassification,
    IngestionRequest,
    IngestionResponse,
    IngestionRunSummary,
    IngestionTotals,
    NormalizedObservation,
    RejectedRecord,
    SourceIngestionResult,
)
from app.core.config import Settings
from app.db.mongo import DatabaseUnavailableError
from app.providers.exceptions import ProviderError
from app.providers.nasa_power import DEFAULT_PARAMETERS, NasaPowerClient
from app.providers.openaq import OpenAQClient
from app.repositories.environmental_data import EnvironmentalDataRepository
from app.services.aggregation import compute_bucket_aggregates, floor_to_bucket
from app.services.data_validation import (
    validate_nasa_power_record,
    validate_openaq_observation,
)

logger = logging.getLogger(__name__)


def _recompute_affected_aggregates(
    repo: EnvironmentalDataRepository,
    *,
    accepted: list[NormalizedObservation],
    data_classification: DataClassification,
    provider: str,
    interval_minutes: int,
    aggregate_retention_days: int,
    now_utc: datetime,
) -> int:
    if not accepted:
        return 0

    effective_interval = (
        1440
        if data_classification == "meteorological_observation"
        and any(obs.metadata.get("temporal_resolution") == "daily" for obs in accepted)
        else interval_minutes
    )
    bucket_starts = [
        floor_to_bucket(obs.observed_at_utc, effective_interval) for obs in accepted
    ]
    range_start = min(bucket_starts)
    range_end = max(bucket_starts) + timedelta(minutes=effective_interval)
    spatial_ids = {obs.spatial_id for obs in accepted}

    # Recompute strictly from deduplicated raw observations stored in MongoDB
    # so repeated runs never double-count samples.
    stored_raw = repo.query_observations_in_range(
        data_classification=data_classification,
        range_start_utc=range_start,
        range_end_utc=range_end,
        now_utc=now_utc,
        provider=provider,
        spatial_ids=spatial_ids,
    )
    aggregates = compute_bucket_aggregates(
        stored_raw,
        interval_minutes=interval_minutes,
        aggregate_retention_days=aggregate_retention_days,
        computed_at_utc=now_utc,
    )
    for agg in aggregates:
        repo.upsert_aggregate(agg)
    return len(aggregates)


def _ingest_openaq(
    *,
    request: IngestionRequest,
    settings: Settings,
    openaq_client: OpenAQClient,
    repo: EnvironmentalDataRepository,
    batch_limit: int,
    retrieved_at_utc: datetime,
) -> SourceIngestionResult:
    location_ids = request.resolve_openaq_location_ids()
    if not location_ids:
        return SourceIngestionResult(
            source="openaq",
            status="validation_error",
            error_message="Provide location_id or location_ids when ingesting OpenAQ observations.",
        )

    if any(loc_id <= 0 for loc_id in location_ids):
        return SourceIngestionResult(
            source="openaq",
            status="validation_error",
            error_message="All OpenAQ location IDs must be positive integers.",
        )

    if len(location_ids) > MAX_OPENAQ_LOCATIONS_PER_RUN:
        return SourceIngestionResult(
            source="openaq",
            status="validation_error",
            error_message=(
                f"At most {MAX_OPENAQ_LOCATIONS_PER_RUN} OpenAQ locations may be ingested "
                "in a single manual run."
            ),
        )

    accepted_all: list[NormalizedObservation] = []
    rejected: list[RejectedRecord] = []
    conflicts: list[ConflictRecord] = []
    failed_locations: dict[str, str] = {}
    succeeded_locations: list[int] = []
    total_received = 0
    truncated = False
    inserted = 0
    duplicate = 0
    conflict_count = 0

    for loc_id in location_ids:
        remaining_budget = batch_limit - total_received
        if remaining_budget <= 0:
            truncated = True
            break

        try:
            location, raw_observations = openaq_client.get_location_observations(loc_id)
        except ProviderError as exc:
            failed_locations[str(loc_id)] = exc.message
            continue

        succeeded_locations.append(loc_id)
        if len(raw_observations) > remaining_budget:
            truncated = True
        bounded_batch = raw_observations[:remaining_budget]
        total_received += len(bounded_batch)

        for raw_obs in bounded_batch:
            normalized, rejection = validate_openaq_observation(
                raw_obs,
                location,
                settings=settings,
                retrieved_at_utc=retrieved_at_utc,
            )
            if rejection is not None or normalized is None:
                if rejection is not None:
                    rejected.append(rejection)
                continue
            accepted_all.append(normalized)

    if not succeeded_locations and failed_locations:
        first_err = next(iter(failed_locations.values()))
        return SourceIngestionResult(
            source="openaq",
            status="provider_error",
            failed_locations=failed_locations,
            error_message=first_err,
        )

    try:
        for obs in accepted_all:
            outcome, conflict = repo.insert_observation(obs)
            if outcome == "inserted":
                inserted += 1
            elif outcome == "duplicate":
                duplicate += 1
            else:
                conflict_count += 1
                if conflict is not None:
                    conflicts.append(conflict)

        agg_count = 0
        if request.compute_aggregates and accepted_all:
            agg_count = _recompute_affected_aggregates(
                repo,
                accepted=accepted_all,
                data_classification="station_observation",
                provider="openaq",
                interval_minutes=settings.aggregation_interval_minutes,
                aggregate_retention_days=settings.aggregate_retention_days,
                now_utc=retrieved_at_utc,
            )
    except DatabaseUnavailableError as exc:
        return SourceIngestionResult(
            source="openaq",
            status="database_error",
            received=total_received,
            accepted=len(accepted_all),
            inserted=inserted,
            duplicate=duplicate,
            conflict=conflict_count,
            rejected=len(rejected),
            truncated=truncated,
            location_ids_processed=succeeded_locations,
            failed_locations=failed_locations,
            error_message=exc.message,
            rejection_reasons=rejected,
            conflicts=conflicts,
        )

    # Determine accurate status: never treat all-rejected HTTP 200 payload as clean "ok".
    if total_received > 0 and not accepted_all and rejected:
        status = "validation_error"
        error_msg = "All fetched OpenAQ records failed validation; none were persisted."
    elif failed_locations:
        status = "partial"
        error_msg = (
            f"{len(failed_locations)} of {len(location_ids)} OpenAQ location(s) failed."
        )
    else:
        status = "ok"
        error_msg = None

    return SourceIngestionResult(
        source="openaq",
        status=status,
        received=total_received,
        accepted=len(accepted_all),
        inserted=inserted,
        duplicate=duplicate,
        conflict=conflict_count,
        rejected=len(rejected),
        aggregates_upserted=agg_count,
        truncated=truncated,
        error_message=error_msg,
        location_ids_processed=succeeded_locations,
        failed_locations=failed_locations,
        rejection_reasons=rejected,
        conflicts=conflicts,
    )


def _ingest_nasa_power(
    *,
    request: IngestionRequest,
    settings: Settings,
    nasa_client: NasaPowerClient,
    repo: EnvironmentalDataRepository,
    batch_limit: int,
    retrieved_at_utc: datetime,
) -> SourceIngestionResult:
    required = {
        "start_date": request.start_date,
        "end_date": request.end_date,
        "lat_min": request.lat_min,
        "lat_max": request.lat_max,
        "lon_min": request.lon_min,
        "lon_max": request.lon_max,
    }
    missing = [key for key, value in required.items() if value is None]
    if missing:
        return SourceIngestionResult(
            source="nasa_power",
            status="validation_error",
            error_message=(
                f"Missing required NASA POWER fields: {', '.join(missing)}."
            ),
        )

    try:
        result = nasa_client.fetch_regional_daily(
            start_date=request.start_date,  # type: ignore[arg-type]
            end_date=request.end_date,  # type: ignore[arg-type]
            lat_min=float(request.lat_min),  # type: ignore[arg-type]
            lat_max=float(request.lat_max),  # type: ignore[arg-type]
            lon_min=float(request.lon_min),  # type: ignore[arg-type]
            lon_max=float(request.lon_max),  # type: ignore[arg-type]
            parameters=request.parameters or list(DEFAULT_PARAMETERS),
            community=request.community,
        )
    except ProviderError as exc:
        return SourceIngestionResult(
            source="nasa_power",
            status="provider_error",
            error_message=exc.message,
        )

    truncated = len(result.records) > batch_limit
    bounded_batch = result.records[:batch_limit]

    accepted: list[NormalizedObservation] = []
    rejected: list[RejectedRecord] = []
    conflicts: list[ConflictRecord] = []
    inserted = 0
    duplicate = 0
    conflict_count = 0

    for raw_rec in bounded_batch:
        normalized, rejection = validate_nasa_power_record(
            raw_rec,
            result,
            settings=settings,
            retrieved_at_utc=retrieved_at_utc,
        )
        if rejection is not None or normalized is None:
            if rejection is not None:
                rejected.append(rejection)
            continue
        accepted.append(normalized)

    try:
        for obs in accepted:
            outcome, conflict = repo.insert_observation(obs)
            if outcome == "inserted":
                inserted += 1
            elif outcome == "duplicate":
                duplicate += 1
            else:
                conflict_count += 1
                if conflict is not None:
                    conflicts.append(conflict)

        agg_count = 0
        if request.compute_aggregates and accepted:
            agg_count = _recompute_affected_aggregates(
                repo,
                accepted=accepted,
                data_classification="meteorological_observation",
                provider="nasa_power",
                interval_minutes=settings.aggregation_interval_minutes,
                aggregate_retention_days=settings.aggregate_retention_days,
                now_utc=retrieved_at_utc,
            )
    except DatabaseUnavailableError as exc:
        return SourceIngestionResult(
            source="nasa_power",
            status="database_error",
            received=len(bounded_batch),
            accepted=len(accepted),
            inserted=inserted,
            duplicate=duplicate,
            conflict=conflict_count,
            rejected=len(rejected),
            truncated=truncated,
            error_message=exc.message,
            rejection_reasons=rejected,
            conflicts=conflicts,
        )

    if len(bounded_batch) > 0 and not accepted and rejected:
        status = "validation_error"
        error_msg = (
            "All fetched NASA POWER records were rejected or missing (-999 sentinel); "
            "none were persisted."
        )
    else:
        status = "ok"
        error_msg = None

    return SourceIngestionResult(
        source="nasa_power",
        status=status,
        received=len(bounded_batch),
        accepted=len(accepted),
        inserted=inserted,
        duplicate=duplicate,
        conflict=conflict_count,
        rejected=len(rejected),
        aggregates_upserted=agg_count,
        truncated=truncated,
        error_message=error_msg,
        rejection_reasons=rejected,
        conflicts=conflicts,
    )


def run_controlled_ingestion(
    request: IngestionRequest,
    *,
    settings: Settings,
    openaq_client: OpenAQClient,
    nasa_client: NasaPowerClient,
    repo: EnvironmentalDataRepository,
) -> IngestionResponse:
    """Execute one bounded, manual ingestion run across requested sources."""
    started_at = datetime.now(timezone.utc)
    start_mono = time.monotonic()
    run_id = str(uuid4())

    batch_limit = (
        min(request.max_batch_size, settings.max_ingestion_batch_size)
        if request.max_batch_size is not None
        else settings.max_ingestion_batch_size
    )

    openaq_result: SourceIngestionResult | None = None
    nasa_result: SourceIngestionResult | None = None

    if request.source in ("openaq", "both"):
        openaq_result = _ingest_openaq(
            request=request,
            settings=settings,
            openaq_client=openaq_client,
            repo=repo,
            batch_limit=batch_limit,
            retrieved_at_utc=started_at,
        )

    if request.source in ("nasa_power", "both"):
        nasa_result = _ingest_nasa_power(
            request=request,
            settings=settings,
            nasa_client=nasa_client,
            repo=repo,
            batch_limit=batch_limit,
            retrieved_at_utc=started_at,
        )

    source_results = [r for r in (openaq_result, nasa_result) if r is not None]
    totals = IngestionTotals(
        received=sum(r.received for r in source_results),
        accepted=sum(r.accepted for r in source_results),
        inserted=sum(r.inserted for r in source_results),
        duplicate=sum(r.duplicate for r in source_results),
        conflict=sum(r.conflict for r in source_results),
        rejected=sum(r.rejected for r in source_results),
        aggregates_upserted=sum(r.aggregates_upserted for r in source_results),
    )

    ok_count = sum(1 for r in source_results if r.status == "ok")
    partial_count = sum(1 for r in source_results if r.status == "partial")
    if ok_count == len(source_results) and ok_count > 0:
        overall_status = "ok"
    elif ok_count > 0 or partial_count > 0:
        overall_status = "partial"
    else:
        overall_status = "failed"

    completed_at = datetime.now(timezone.utc)
    duration_ms = round((time.monotonic() - start_mono) * 1000, 2)

    per_source_status = {r.source: r.status for r in source_results}
    error_details = {
        r.source: r.error_message for r in source_results if r.error_message
    }

    repo.record_ingestion_run(
        IngestionRunSummary(
            run_id=run_id,
            status=overall_status,
            started_at_utc=started_at,
            completed_at_utc=completed_at,
            providers=[r.source for r in source_results],
            per_source_status=per_source_status,
            error_details=error_details,
            totals=totals,
        )
    )

    logger.info(
        "Ingestion run finished: run_id=%s status=%s providers=%s inserted=%d duplicate=%d conflict=%d rejected=%d",
        run_id,
        overall_status,
        ",".join(per_source_status.keys()),
        totals.inserted,
        totals.duplicate,
        totals.conflict,
        totals.rejected,
    )

    return IngestionResponse(
        run_id=run_id,
        status=overall_status,
        started_at_utc=started_at,
        completed_at_utc=completed_at,
        duration_ms=duration_ms,
        max_batch_size=batch_limit,
        openaq=openaq_result,
        nasa_power=nasa_result,
        totals=totals,
    )
