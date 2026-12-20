"""Idempotent time-bucket aggregation for validated, deduplicated observations."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import statistics

from app.api.schemas.data_pipeline import AggregateRecord, NormalizedObservation


def floor_to_bucket(timestamp_utc: datetime, interval_minutes: int) -> datetime:
    """Floor a UTC timestamp down to the start of its fixed-width interval bucket."""
    dt = (
        timestamp_utc.replace(tzinfo=timezone.utc)
        if timestamp_utc.tzinfo is None
        else timestamp_utc.astimezone(timezone.utc)
    )
    epoch_seconds = int(dt.timestamp())
    interval_seconds = interval_minutes * 60
    bucket_epoch = (epoch_seconds // interval_seconds) * interval_seconds
    return datetime.fromtimestamp(bucket_epoch, tz=timezone.utc)


def build_aggregate_key(
    *,
    provider: str,
    data_classification: str,
    spatial_id: str,
    parameter: str,
    unit: str | None,
    interval_minutes: int,
    bucket_start_utc: datetime,
) -> str:
    """Deterministic key preventing duplicate aggregate rows across recomputations."""
    parts = [
        provider.strip().lower(),
        data_classification,
        spatial_id.strip(),
        parameter.strip(),
        unit or "",
        str(interval_minutes),
        bucket_start_utc.astimezone(timezone.utc).isoformat(),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def compute_bucket_aggregates(
    observations: list[NormalizedObservation],
    *,
    interval_minutes: int,
    aggregate_retention_days: int,
    computed_at_utc: datetime | None = None,
) -> list[AggregateRecord]:
    """Compute compact statistics grouped strictly by provider, class, spatial ID, parameter, unit, and bucket.

    Deduplicates inputs by `dedup_key` before aggregating so repeated records in the
    same batch never inflate sample counts.
    """
    now_utc = computed_at_utc or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    else:
        now_utc = now_utc.astimezone(timezone.utc)

    expires_at_utc = now_utc + timedelta(days=aggregate_retention_days)

    # Deduplicate by stable identity key to protect counts even in direct unit calls.
    unique_by_key: dict[str, NormalizedObservation] = {}
    for obs in observations:
        if obs.dedup_key not in unique_by_key:
            unique_by_key[obs.dedup_key] = obs

    groups: dict[tuple[str, str, str, int | None, str, str | None, datetime, int], list[float]] = defaultdict(list)

    for obs in unique_by_key.values():
        effective_interval = (
            1440
            if obs.data_classification == "meteorological_observation"
            and obs.metadata.get("temporal_resolution") == "daily"
            else interval_minutes
        )
        bucket_start = floor_to_bucket(obs.observed_at_utc, effective_interval)
        group_key = (
            obs.provider,
            obs.data_classification,
            obs.spatial_id,
            obs.location_id,
            obs.parameter,
            obs.unit,
            bucket_start,
            effective_interval,
        )
        groups[group_key].append(obs.value)

    aggregates: list[AggregateRecord] = []
    for (
        provider,
        data_classification,
        spatial_id,
        location_id,
        parameter,
        unit,
        bucket_start,
        effective_interval,
    ), values in sorted(groups.items(), key=lambda item: (item[0][6], item[0][2], item[0][4])):
        bucket_end = bucket_start + timedelta(minutes=effective_interval)
        count = len(values)
        mean_val = round(sum(values) / count, 4)
        min_val = round(min(values), 4)
        max_val = round(max(values), 4)
        std_val = round(statistics.stdev(values), 4) if count >= 2 else None

        aggregates.append(
            AggregateRecord(
                aggregate_key=build_aggregate_key(
                    provider=provider,
                    data_classification=data_classification,
                    spatial_id=spatial_id,
                    parameter=parameter,
                    unit=unit,
                    interval_minutes=effective_interval,
                    bucket_start_utc=bucket_start,
                ),
                provider=provider,
                data_classification=data_classification,  # type: ignore[arg-type]
                spatial_id=spatial_id,
                location_id=location_id,
                parameter=parameter,
                unit=unit,
                interval_minutes=effective_interval,
                bucket_start_utc=bucket_start,
                bucket_end_utc=bucket_end,
                sample_count=count,
                mean=mean_val,
                min_value=min_val,
                max_value=max_val,
                std_dev=std_val,
                aggregation_method="arithmetic_summary",
                computed_at_utc=now_utc,
                expires_at_utc=expires_at_utc,
            )
        )

    return aggregates
