"""Read-only MongoDB audit and honest LSTM/ConvLSTM data-readiness assessment."""

from collections import defaultdict
from datetime import datetime, timezone
import statistics
from typing import Any

from app.api.schemas.datasets import (
    DatasetReadinessResponse,
    ModelReadinessStatus,
    ParameterAvailability,
    SpatialCoverageSummary,
)
from app.core.config import Settings
from app.db.mongo import (
    AGGREGATES_COLLECTION,
    INGESTION_RUNS_COLLECTION,
    RAW_AIR_QUALITY_COLLECTION,
    RAW_METEOROLOGY_COLLECTION,
    DatabaseUnavailableError,
    MongoManager,
)

# Minimum practical thresholds for reporting feasibility (transparent & documented).
LSTM_MIN_RECORDS_PER_STATION_PARAM = 24
LSTM_MIN_DISTINCT_DAYS = 2
CONVLSTM_MIN_STATIONS = 4
CONVLSTM_MIN_RECORDS_PER_STATION = 12
CONVLSTM_MIN_DISTINCT_DAYS = 2


def _ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _median_interval_minutes(timestamps: list[datetime]) -> float | None:
    unique_sorted = sorted(set(timestamps))
    if len(unique_sorted) < 2:
        return None
    deltas = [
        (unique_sorted[i] - unique_sorted[i - 1]).total_seconds() / 60.0
        for i in range(1, len(unique_sorted))
        if unique_sorted[i] > unique_sorted[i - 1]
    ]
    if not deltas:
        return None
    return round(statistics.median(deltas), 2)


def _summarize_parameters(
    docs: list[dict[str, Any]],
    classification: str,
) -> list[ParameterAvailability]:
    groups: dict[tuple[str, str | None], list[dict[str, Any]]] = defaultdict(list)
    for doc in docs:
        param = str(doc.get("parameter") or "").strip()
        if not param:
            continue
        unit = doc.get("unit")
        groups[(param, unit)].append(doc)

    summaries: list[ParameterAvailability] = []
    for (param, unit), items in sorted(groups.items()):
        times = [
            _ensure_utc(item["observed_at_utc"])
            for item in items
            if isinstance(item.get("observed_at_utc"), datetime)
        ]
        times = [t for t in times if t is not None]
        distinct_days = len({t.date().isoformat() for t in times})
        spatial_ids = {str(item["spatial_id"]) for item in items if item.get("spatial_id")}
        missing_vals = sum(1 for item in items if item.get("value") is None)

        summaries.append(
            ParameterAvailability(
                parameter=param,
                unit=unit,
                data_classification=classification,
                record_count=len(items),
                distinct_spatial_ids=len(spatial_ids),
                earliest_utc=min(times) if times else None,
                latest_utc=max(times) if times else None,
                distinct_days=distinct_days,
                median_interval_minutes=_median_interval_minutes(times),
                missing_value_count=missing_vals,
            )
        )
    return summaries


def audit_database_readiness(
    settings: Settings,
    mongo_manager: MongoManager | None = None,
    *,
    database_override: Any | None = None,
    now_utc: datetime | None = None,
) -> DatasetReadinessResponse:
    """Perform a strictly read-only audit of persisted environmental data."""
    ref_now = _ensure_utc(now_utc) or datetime.now(timezone.utc)
    retention_note = (
        f"Current raw observation retention is {settings.raw_data_retention_hours} hours "
        f"(aggregates retained {settings.aggregate_retention_days} days). "
        "Multi-week LSTM/ConvLSTM training typically requires archiving longer historical "
        "observations separately; this increment does not modify retention settings."
    )

    db = database_override
    connected = database_override is not None
    detail = "Connected to provided database handle."

    if db is None:
        if mongo_manager is None:
            connected = False
            detail = "MongoDB manager not supplied."
        else:
            connected, detail, _lat = mongo_manager.ping()
            if connected:
                try:
                    db = mongo_manager.get_database()
                except DatabaseUnavailableError as exc:
                    connected = False
                    detail = exc.message

    if not connected or db is None:
        unavailable_reason = [f"MongoDB is unavailable: {detail}"]
        return DatasetReadinessResponse(
            evaluated_at_utc=ref_now,
            database_connected=False,
            database_detail=detail,
            spatial_coverage=SpatialCoverageSummary(
                air_quality_stations=0,
                meteorology_grid_points=0,
            ),
            retention_policy_hours=settings.raw_data_retention_hours,
            aggregate_retention_days=settings.aggregate_retention_days,
            retention_policy_note=retention_note,
            lstm_readiness=ModelReadinessStatus(
                model_type="lstm",
                feasible=False,
                status="insufficient_data",
                reasons=unavailable_reason,
                requirements={
                    "min_records_per_station_parameter": LSTM_MIN_RECORDS_PER_STATION_PARAM,
                    "min_distinct_days": LSTM_MIN_DISTINCT_DAYS,
                },
            ),
            convlstm_readiness=ModelReadinessStatus(
                model_type="convlstm",
                feasible=False,
                status="insufficient_data",
                reasons=unavailable_reason,
                requirements={
                    "min_stations": CONVLSTM_MIN_STATIONS,
                    "min_records_per_station": CONVLSTM_MIN_RECORDS_PER_STATION,
                    "min_distinct_days": CONVLSTM_MIN_DISTINCT_DAYS,
                },
            ),
        )

    projection = {
        "_id": 0,
        "provider": 1,
        "spatial_id": 1,
        "location_id": 1,
        "sensor_id": 1,
        "parameter": 1,
        "unit": 1,
        "value": 1,
        "latitude": 1,
        "longitude": 1,
        "observed_at_utc": 1,
        "expires_at_utc": 1,
    }
    aq_docs = list(db[RAW_AIR_QUALITY_COLLECTION].find({}, projection))
    met_docs = list(db[RAW_METEOROLOGY_COLLECTION].find({}, projection))
    agg_count = db[AGGREGATES_COLLECTION].count_documents({})
    runs_count = db[INGESTION_RUNS_COLLECTION].count_documents({})

    window_cutoff_secs = settings.raw_data_retention_hours * 3600
    active_aq = sum(
        1
        for d in aq_docs
        if isinstance(d.get("observed_at_utc"), datetime)
        and (ref_now - _ensure_utc(d["observed_at_utc"])).total_seconds() <= window_cutoff_secs  # type: ignore[operator]
    )
    active_met = sum(
        1
        for d in met_docs
        if isinstance(d.get("observed_at_utc"), datetime)
        and (ref_now - _ensure_utc(d["observed_at_utc"])).total_seconds() <= window_cutoff_secs  # type: ignore[operator]
    )

    all_docs = aq_docs + met_docs
    all_times = [
        _ensure_utc(d["observed_at_utc"])
        for d in all_docs
        if isinstance(d.get("observed_at_utc"), datetime)
    ]
    all_times = [t for t in all_times if t is not None]
    distinct_providers = sorted({str(d["provider"]) for d in all_docs if d.get("provider")})
    distinct_stations = sorted({str(d["spatial_id"]) for d in aq_docs if d.get("spatial_id")})
    distinct_met_grids = {str(d["spatial_id"]) for d in met_docs if d.get("spatial_id")}

    coords = [
        (float(d["latitude"]), float(d["longitude"]), str(d.get("spatial_id") or ""))
        for d in all_docs
        if isinstance(d.get("latitude"), (int, float))
        and isinstance(d.get("longitude"), (int, float))
    ]
    bbox = None
    coord_sample: list[dict[str, Any]] = []
    if coords:
        lats = [c[0] for c in coords]
        lons = [c[1] for c in coords]
        bbox = {
            "lat_min": min(lats),
            "lat_max": max(lats),
            "lon_min": min(lons),
            "lon_max": max(lons),
        }
        seen_spatial: set[str] = set()
        for lat, lon, sid in coords:
            if sid in seen_spatial:
                continue
            seen_spatial.add(sid)
            coord_sample.append({"spatial_id": sid, "latitude": lat, "longitude": lon})
            if len(coord_sample) >= 10:
                break

    aq_params = _summarize_parameters(aq_docs, "station_observation")
    met_params = _summarize_parameters(met_docs, "meteorological_observation")

    # Assess LSTM feasibility honestly from per-(station, parameter) history.
    lstm_reasons: list[str] = []
    best_station_param_count = 0
    best_station_param_days = 0
    station_param_times: dict[tuple[str, str], list[datetime]] = defaultdict(list)
    for d in aq_docs:
        sid = d.get("spatial_id")
        param = d.get("parameter")
        ts = _ensure_utc(d.get("observed_at_utc"))
        if sid and param and ts is not None:
            station_param_times[(str(sid), str(param))].append(ts)

    for times in station_param_times.values():
        cnt = len(times)
        days = len({t.date().isoformat() for t in times})
        if cnt > best_station_param_count:
            best_station_param_count = cnt
            best_station_param_days = days

    if not aq_docs:
        lstm_reasons.append(
            "No OpenAQ station observations are persisted in raw_air_quality_observations."
        )
    else:
        if best_station_param_count < LSTM_MIN_RECORDS_PER_STATION_PARAM:
            lstm_reasons.append(
                f"Maximum observations for any single (station, pollutant) pair is "
                f"{best_station_param_count}; at least {LSTM_MIN_RECORDS_PER_STATION_PARAM} "
                "chronological observations are required."
            )
        if best_station_param_days < LSTM_MIN_DISTINCT_DAYS:
            lstm_reasons.append(
                f"Observed history spans {best_station_param_days} distinct day(s); at least "
                f"{LSTM_MIN_DISTINCT_DAYS} distinct days are required for chronological splits."
            )
    if not met_docs:
        lstm_reasons.append(
            "Note: No NASA POWER meteorological records are stored yet (pollutant-only features would be available once station history is collected)."
        )

    lstm_feasible = (
        len(aq_docs) > 0
        and best_station_param_count >= LSTM_MIN_RECORDS_PER_STATION_PARAM
        and best_station_param_days >= LSTM_MIN_DISTINCT_DAYS
    )

    # Assess ConvLSTM feasibility honestly from multi-station spatial coverage + repeated timestamps.
    conv_reasons: list[str] = []
    station_counts: dict[str, int] = defaultdict(int)
    for d in aq_docs:
        if d.get("spatial_id"):
            station_counts[str(d["spatial_id"])] += 1
    well_covered_stations = sum(
        1 for cnt in station_counts.values() if cnt >= CONVLSTM_MIN_RECORDS_PER_STATION
    )
    aq_days = len(
        {
            _ensure_utc(d["observed_at_utc"]).date().isoformat()  # type: ignore[union-attr]
            for d in aq_docs
            if isinstance(d.get("observed_at_utc"), datetime)
        }
    )

    if len(distinct_stations) < CONVLSTM_MIN_STATIONS:
        conv_reasons.append(
            f"Only {len(distinct_stations)} distinct OpenAQ station(s) persisted; at least "
            f"{CONVLSTM_MIN_STATIONS} spatially distributed stations are required to populate a grid."
        )
    if well_covered_stations < CONVLSTM_MIN_STATIONS:
        conv_reasons.append(
            f"Only {well_covered_stations} station(s) have >= {CONVLSTM_MIN_RECORDS_PER_STATION} "
            "repeated observations; sparse cells cannot be artificially filled."
        )
    if aq_days < CONVLSTM_MIN_DISTINCT_DAYS:
        conv_reasons.append(
            f"Air-quality observations cover {aq_days} distinct day(s); at least "
            f"{CONVLSTM_MIN_DISTINCT_DAYS} distinct days are required for spatial-temporal sequences."
        )

    conv_feasible = (
        len(distinct_stations) >= CONVLSTM_MIN_STATIONS
        and well_covered_stations >= CONVLSTM_MIN_STATIONS
        and aq_days >= CONVLSTM_MIN_DISTINCT_DAYS
    )

    return DatasetReadinessResponse(
        evaluated_at_utc=ref_now,
        database_connected=True,
        database_detail=detail,
        air_quality_raw_count=len(aq_docs),
        meteorology_raw_count=len(met_docs),
        aggregates_count=agg_count,
        ingestion_runs_count=runs_count,
        active_window_air_quality_count=active_aq,
        active_window_meteorology_count=active_met,
        distinct_providers=distinct_providers,
        distinct_stations=distinct_stations,
        earliest_utc=min(all_times) if all_times else None,
        latest_utc=max(all_times) if all_times else None,
        distinct_days=len({t.date().isoformat() for t in all_times}),
        air_quality_parameters=aq_params,
        meteorology_parameters=met_params,
        spatial_coverage=SpatialCoverageSummary(
            air_quality_stations=len(distinct_stations),
            meteorology_grid_points=len(distinct_met_grids),
            bounding_box=bbox,
            coordinate_sample=coord_sample,
        ),
        retention_policy_hours=settings.raw_data_retention_hours,
        aggregate_retention_days=settings.aggregate_retention_days,
        retention_policy_note=retention_note,
        lstm_readiness=ModelReadinessStatus(
            model_type="lstm",
            feasible=lstm_feasible,
            status="ready" if lstm_feasible else "insufficient_data",
            reasons=lstm_reasons,
            requirements={
                "min_records_per_station_parameter": LSTM_MIN_RECORDS_PER_STATION_PARAM,
                "min_distinct_days": LSTM_MIN_DISTINCT_DAYS,
                "observed_best_station_param_count": best_station_param_count,
                "observed_best_station_param_days": best_station_param_days,
            },
        ),
        convlstm_readiness=ModelReadinessStatus(
            model_type="convlstm",
            feasible=conv_feasible,
            status="ready" if conv_feasible else "insufficient_data",
            reasons=conv_reasons,
            requirements={
                "min_stations": CONVLSTM_MIN_STATIONS,
                "min_records_per_station": CONVLSTM_MIN_RECORDS_PER_STATION,
                "min_distinct_days": CONVLSTM_MIN_DISTINCT_DAYS,
                "observed_distinct_stations": len(distinct_stations),
                "observed_well_covered_stations": well_covered_stations,
            },
        ),
    )
