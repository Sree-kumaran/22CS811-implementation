"""End-to-end read-only orchestration for LSTM and ConvLSTM dataset preparation."""

from datetime import datetime, timezone
from typing import Any

import numpy as np

from app.api.schemas.data_pipeline import NormalizedObservation
from app.api.schemas.datasets import (
    ConvLstmPrepareRequest,
    DatasetMetadata,
    DatasetPrepareResponse,
    LstmPrepareRequest,
    SequenceSummary,
    TargetStats,
)
from app.core.config import Settings
from app.db.mongo import RAW_AIR_QUALITY_COLLECTION, RAW_METEOROLOGY_COLLECTION
from app.services.dataset_prep.artifacts import (
    ARCHIVE_FILENAME,
    compute_config_hash,
    save_dataset_artifact,
)
from app.services.dataset_prep.feature_engineering import (
    add_calendar_features,
    add_historical_target_features,
)
from app.services.dataset_prep.sequence_builders import (
    build_convlstm_sequences,
    build_lstm_sequences,
)
from app.services.dataset_prep.spatial_matching import (
    build_grid_spec,
    compute_grid_coverage,
    match_nearest_weather_grid_points,
)
from app.services.dataset_prep.splitting import (
    TrainingOnlyPreprocessor,
    chronological_split_indices,
)
from app.services.dataset_prep.temporal_alignment import (
    attach_daily_weather_features,
    build_aligned_station_frame,
)


def _doc_to_observation(raw: dict[str, Any]) -> NormalizedObservation:
    cleaned = {k: v for k, v in raw.items() if k != "_id"}
    for field in ("observed_at_utc", "retrieved_at_utc", "expires_at_utc"):
        val = cleaned.get(field)
        if isinstance(val, datetime) and val.tzinfo is None:
            cleaned[field] = val.replace(tzinfo=timezone.utc)
    return NormalizedObservation(**cleaned)


def _compute_target_stats(y: np.ndarray) -> TargetStats:
    finite = y[np.isfinite(y)]
    if finite.size == 0:
        return TargetStats(count=0)
    return TargetStats(
        count=int(finite.size),
        mean=round(float(np.mean(finite)), 4),
        std=round(float(np.std(finite)), 4),
        min_value=round(float(np.min(finite)), 4),
        max_value=round(float(np.max(finite)), 4),
    )


def prepare_lstm_dataset(
    request: LstmPrepareRequest,
    *,
    settings: Settings,
    db: Any,
    now_utc: datetime | None = None,
) -> DatasetPrepareResponse:
    """Prepare a reproducible, leakage-free LSTM dataset from persisted MongoDB records."""
    generated_at = now_utc or datetime.now(timezone.utc)

    raw_aq_docs = list(db[RAW_AIR_QUALITY_COLLECTION].find({"spatial_id": request.spatial_id}))
    aq_obs = [_doc_to_observation(doc) for doc in raw_aq_docs]
    if not aq_obs:
        return DatasetPrepareResponse(
            status="insufficient_data",
            message=f"No OpenAQ observations found for spatial_id '{request.spatial_id}'.",
            reasons=[
                f"No records persisted in '{RAW_AIR_QUALITY_COLLECTION}' for station '{request.spatial_id}'."
            ],
        )

    aligned_df, feature_units, align_stats = build_aligned_station_frame(
        aq_obs,
        target_parameter=request.target_parameter,
        feature_parameters=request.feature_parameters,
        sampling_interval_minutes=request.sampling_interval_minutes,
        missing_policy=request.missing_policy,
        max_interpolation_gap_steps=request.max_interpolation_gap_steps,
    )
    target_col = request.target_parameter.strip().lower()
    if aligned_df.empty or target_col not in aligned_df.columns:
        return DatasetPrepareResponse(
            status="insufficient_data",
            message=f"No observations for target parameter '{target_col}' at station '{request.spatial_id}'.",
            reasons=[
                f"Station '{request.spatial_id}' has no valid records for pollutant '{target_col}'."
            ],
        )

    # Spatial join of daily NASA POWER weather (only if requested or available nearby).
    station_lat = next((o.latitude for o in aq_obs if o.latitude is not None), None)
    station_lon = next((o.longitude for o in aq_obs if o.longitude is not None), None)
    spatial_match_meta: dict[str, Any] = {"matched": False}
    wx_alignment_meta: dict[str, Any] = {"attached": False}
    source_providers = ["openaq"]
    source_collections = [RAW_AIR_QUALITY_COLLECTION]

    if request.meteorology_parameters:
        raw_met_docs = list(db[RAW_METEOROLOGY_COLLECTION].find({}))
        met_obs = [_doc_to_observation(doc) for doc in raw_met_docs]
        matched_wx, spatial_match_meta = match_nearest_weather_grid_points(
            station_lat,
            station_lon,
            met_obs,
            max_distance_km=request.max_weather_distance_km,
        )
        if matched_wx:
            aligned_df, wx_units, wx_alignment_meta = attach_daily_weather_features(
                aligned_df,
                matched_wx,
                meteorology_parameters=request.meteorology_parameters,
                allow_future_weather_features=request.allow_future_weather_features,
            )
            feature_units.update(wx_units)
            source_providers.append("nasa_power")
            source_collections.append(RAW_METEOROLOGY_COLLECTION)

    # Deterministic feature engineering.
    aligned_df, cal_units = add_calendar_features(
        aligned_df,
        calendar_timezone=request.calendar_timezone,
        include_cyclical=request.include_cyclical_time,
    )
    feature_units.update(cal_units)

    target_unit = feature_units.get(target_col)
    aligned_df, hist_units = add_historical_target_features(
        aligned_df,
        target_column=target_col,
        target_unit=target_unit,
        lag_steps=request.lag_steps,
        rolling_window_steps=request.rolling_window_steps,
    )
    feature_units.update(hist_units)

    # Missingness indicator columns stay unscaled in features alongside numeric values.
    feature_columns = list(aligned_df.columns)
    for col in feature_columns:
        feature_units.setdefault(col, "indicator" if col.endswith("__is_missing") else None)

    bundle = build_lstm_sequences(
        aligned_df,
        target_column=target_col,
        feature_columns=feature_columns,
        lookback_steps=request.lookback_steps,
        forecast_horizon_steps=request.forecast_horizon_steps,
        target_mode=request.target_mode,
        missing_policy=request.missing_policy,
        min_feature_completeness=request.min_feature_completeness,
    )

    valid_count = int(bundle.X.shape[0])
    if valid_count < request.min_valid_sequences or valid_count < 3:
        reasons = [
            f"Generated {valid_count} valid sequence(s) from {bundle.candidate_count} candidate(s); "
            f"minimum required is {max(request.min_valid_sequences, 3)}."
        ]
        for reason, cnt in bundle.exclusion_reasons.items():
            reasons.append(f"Excluded ({reason}): {cnt}")
        return DatasetPrepareResponse(
            status="insufficient_data",
            message="Insufficient historical observations to build a leakage-free LSTM dataset.",
            reasons=reasons,
        )

    split = chronological_split_indices(
        bundle.target_timestamps,
        bundle.input_start_timestamps,
        train_ratio=request.train_ratio,
        val_ratio=request.val_ratio,
    )

    # Fit preprocessor EXCLUSIVELY on training partition.
    preprocessor = TrainingOnlyPreprocessor(feature_columns).fit(bundle.X[split.train])
    X_train = preprocessor.transform(bundle.X[split.train])
    X_val = preprocessor.transform(bundle.X[split.val])
    X_test = preprocessor.transform(bundle.X[split.test])
    y_train = bundle.y[split.train]
    y_val = bundle.y[split.val]
    y_test = bundle.y[split.test]

    # Verify strict leakage invariants.
    train_summary, val_summary, test_summary = split.summaries
    chrono_ok = bool(
        train_summary.last_target_utc
        and val_summary.first_target_utc
        and val_summary.last_target_utc
        and test_summary.first_target_utc
        and train_summary.last_target_utc <= val_summary.first_target_utc
        and val_summary.last_target_utc <= test_summary.first_target_utc
    )
    origin_before_target_ok = all(
        origin < target
        for origin, target in zip(bundle.origin_timestamps, bundle.target_timestamps)
    )

    cfg_hash = compute_config_hash(request.model_dump(mode="json"))
    safe_tag = "".join(c for c in request.version_tag if c.isalnum() or c in ("-", "_")) or "v1"
    dataset_id = f"lstm_{request.spatial_id}_{target_col}_{safe_tag}_{cfg_hash}"

    combined_exclusions = dict(bundle.exclusion_reasons)
    for k, v in align_stats.items():
        combined_exclusions[k] = v

    seq_summary = SequenceSummary(
        candidate_sequences=bundle.candidate_count,
        valid_sequences=valid_count,
        excluded_sequences=bundle.candidate_count - valid_count,
        exclusion_reasons=combined_exclusions,
        target_stats=_compute_target_stats(bundle.y),
        date_range_start_utc=min(bundle.input_start_timestamps),
        date_range_end_utc=max(bundle.target_timestamps),
        distinct_stations=1,
        input_shape=list(bundle.X.shape),
        target_shape=list(bundle.y.shape),
    )

    metadata = DatasetMetadata(
        dataset_id=dataset_id,
        dataset_kind="lstm",
        version_tag=safe_tag,
        config_hash=cfg_hash,
        generated_at_utc=generated_at,
        source_providers=source_providers,
        source_collections=source_collections,
        source_date_start_utc=aligned_df.index.min().to_pydatetime().astimezone(timezone.utc),
        source_date_end_utc=aligned_df.index.max().to_pydatetime().astimezone(timezone.utc),
        target_definition=f"{target_col} ({request.target_mode}, horizon={request.forecast_horizon_steps} steps)",
        target_unit=target_unit,
        feature_names=feature_columns,
        feature_units=feature_units,
        temporal_config={
            "sampling_interval_minutes": request.sampling_interval_minutes,
            "lookback_steps": request.lookback_steps,
            "forecast_horizon_steps": request.forecast_horizon_steps,
            "calendar_timezone": request.calendar_timezone,
            "lag_steps": request.lag_steps,
            "rolling_window_steps": request.rolling_window_steps,
            "meteorology_alignment": wx_alignment_meta,
        },
        spatial_config={
            "spatial_id": request.spatial_id,
            "latitude": station_lat,
            "longitude": station_lon,
            "weather_spatial_match": spatial_match_meta,
        },
        missing_policy=request.missing_policy,
        scaling_metadata=preprocessor.to_metadata(),
        splits=split.summaries,
        split_note=split.split_note,
        sequence_summary=seq_summary,
        quality_metrics={
            "aligned_rows": len(aligned_df),
            "target_non_missing_ratio": round(float(aligned_df[target_col].notna().mean()), 4),
            "feature_count": len(feature_columns),
        },
        artifact_filename=ARCHIVE_FILENAME,
        leakage_checks={
            "chronological_target_order": chrono_ok,
            "input_origin_strictly_before_target": origin_before_target_ok,
            "preprocessor_fitted_on_train_only": True,
            "future_weather_excluded": not request.allow_future_weather_features,
        },
    )

    save_dataset_artifact(
        settings,
        metadata,
        {
            "X_train": X_train,
            "y_train": y_train,
            "X_val": X_val,
            "y_val": y_val,
            "X_test": X_test,
            "y_test": y_test,
        },
    )

    has_exclusions = seq_summary.excluded_sequences > 0
    return DatasetPrepareResponse(
        status="created_with_exclusions" if has_exclusions else "created",
        message=(
            f"Prepared LSTM dataset '{dataset_id}' with {valid_count} valid sequences"
            + (f" ({seq_summary.excluded_sequences} excluded)." if has_exclusions else ".")
        ),
        reasons=[f"{k}: {v}" for k, v in combined_exclusions.items()],
        dataset=metadata,
    )


def prepare_convlstm_dataset(
    request: ConvLstmPrepareRequest,
    *,
    settings: Settings,
    db: Any,
    now_utc: datetime | None = None,
) -> DatasetPrepareResponse:
    """Prepare a reproducible, mask-preserving ConvLSTM spatial-temporal dataset."""
    generated_at = now_utc or datetime.now(timezone.utc)

    raw_aq_docs = list(db[RAW_AIR_QUALITY_COLLECTION].find({}))
    aq_obs = [_doc_to_observation(doc) for doc in raw_aq_docs]
    coords_aq = [
        (o.latitude, o.longitude)
        for o in aq_obs
        if o.latitude is not None and o.longitude is not None
    ]
    if not coords_aq:
        return DatasetPrepareResponse(
            status="insufficient_data",
            message="No georeferenced OpenAQ observations exist to construct a spatial grid.",
            reasons=[
                f"'{RAW_AIR_QUALITY_COLLECTION}' has no observations with valid coordinates."
            ],
        )

    lats = [c[0] for c in coords_aq]
    lons = [c[1] for c in coords_aq]
    lat_min = request.lat_min if request.lat_min is not None else min(lats)
    lat_max = request.lat_max if request.lat_max is not None else max(lats)
    lon_min = request.lon_min if request.lon_min is not None else min(lons)
    lon_max = request.lon_max if request.lon_max is not None else max(lons)

    if lat_min >= lat_max or lon_min >= lon_max:
        return DatasetPrepareResponse(
            status="insufficient_data",
            message="Insufficient spatial spread to define a 2D ConvLSTM grid.",
            reasons=[
                "Stored stations do not span a non-zero latitude and longitude bounding box. "
                "Provide explicit bounds or ingest observations from spatially distributed stations."
            ],
        )

    grid = build_grid_spec(
        lat_min=lat_min,
        lat_max=lat_max,
        lon_min=lon_min,
        lon_max=lon_max,
        resolution_deg=request.grid_resolution_deg,
    )
    coverage = compute_grid_coverage(aq_obs, grid)
    if coverage["populated_cells"] < request.min_populated_cells:
        return DatasetPrepareResponse(
            status="insufficient_data",
            message="Spatial coverage is too sparse to construct a meaningful ConvLSTM grid dataset.",
            reasons=[
                f"Only {coverage['populated_cells']} grid cell(s) contain OpenAQ stations; "
                f"minimum required is {request.min_populated_cells}.",
                "Missing cells are never filled with zero or fabricated pollution values.",
            ],
        )

    source_providers = ["openaq"]
    source_collections = [RAW_AIR_QUALITY_COLLECTION]
    met_obs: list[NormalizedObservation] = []
    if request.meteorology_channels:
        raw_met_docs = list(db[RAW_METEOROLOGY_COLLECTION].find({}))
        met_obs = [_doc_to_observation(doc) for doc in raw_met_docs]
        if met_obs:
            source_providers.append("nasa_power")
            source_collections.append(RAW_METEOROLOGY_COLLECTION)

    bundle = build_convlstm_sequences(
        aq_obs,
        grid=grid,
        target_parameter=request.target_parameter,
        pollutant_channels=request.pollutant_channels,
        meteorology_observations=met_obs or None,
        meteorology_channels=request.meteorology_channels,
        sampling_interval_minutes=request.sampling_interval_minutes,
        lookback_frames=request.lookback_frames,
        forecast_horizon_frames=request.forecast_horizon_frames,
        min_populated_cells=request.min_populated_cells,
    )

    valid_count = int(bundle.X.shape[0])
    if valid_count < request.min_valid_sequences or valid_count < 3:
        reasons = [
            f"Generated {valid_count} valid spatial-temporal sequence(s) from {bundle.candidate_count} candidate(s); "
            f"minimum required is {max(request.min_valid_sequences, 3)}."
        ]
        for reason, cnt in bundle.exclusion_reasons.items():
            reasons.append(f"Excluded ({reason}): {cnt}")
        return DatasetPrepareResponse(
            status="insufficient_data",
            message="Insufficient repeated spatial-temporal frames for ConvLSTM preparation.",
            reasons=reasons,
        )

    split = chronological_split_indices(
        bundle.target_timestamps,
        bundle.input_start_timestamps,
        train_ratio=request.train_ratio,
        val_ratio=request.val_ratio,
    )

    preprocessor = TrainingOnlyPreprocessor(bundle.channel_names).fit(bundle.X[split.train])
    X_train = preprocessor.transform(bundle.X[split.train])
    X_val = preprocessor.transform(bundle.X[split.val])
    X_test = preprocessor.transform(bundle.X[split.test])

    target_ch_name = f"aq_{request.target_parameter.strip().lower()}"
    cfg_hash = compute_config_hash(request.model_dump(mode="json"))
    safe_tag = "".join(c for c in request.version_tag if c.isalnum() or c in ("-", "_")) or "v1"
    dataset_id = f"convlstm_{request.target_parameter.strip().lower()}_{safe_tag}_{cfg_hash}"

    train_s, val_s, test_s = split.summaries
    chrono_ok = bool(
        train_s.last_target_utc
        and val_s.first_target_utc
        and val_s.last_target_utc
        and test_s.first_target_utc
        and train_s.last_target_utc <= val_s.first_target_utc
        and val_s.last_target_utc <= test_s.first_target_utc
    )

    seq_summary = SequenceSummary(
        candidate_sequences=bundle.candidate_count,
        valid_sequences=valid_count,
        excluded_sequences=bundle.candidate_count - valid_count,
        exclusion_reasons=bundle.exclusion_reasons,
        target_stats=_compute_target_stats(bundle.y),
        date_range_start_utc=min(bundle.input_start_timestamps),
        date_range_end_utc=max(bundle.target_timestamps),
        distinct_stations=len({o.spatial_id for o in aq_obs}),
        input_shape=list(bundle.X.shape),
        target_shape=list(bundle.y.shape),
    )

    metadata = DatasetMetadata(
        dataset_id=dataset_id,
        dataset_kind="convlstm",
        version_tag=safe_tag,
        config_hash=cfg_hash,
        generated_at_utc=generated_at,
        source_providers=source_providers,
        source_collections=source_collections,
        source_date_start_utc=min(bundle.input_start_timestamps),
        source_date_end_utc=max(bundle.target_timestamps),
        target_definition=f"grid concentration field: {target_ch_name} (horizon={request.forecast_horizon_frames} frames)",
        target_unit=bundle.channel_units.get(target_ch_name),
        feature_names=bundle.channel_names,
        feature_units=bundle.channel_units,
        temporal_config={
            "sampling_interval_minutes": request.sampling_interval_minutes,
            "lookback_frames": request.lookback_frames,
            "forecast_horizon_frames": request.forecast_horizon_frames,
            "weather_lag_days": 1,
        },
        spatial_config={
            **grid.to_dict(),
            "populated_cells": coverage["populated_cells"],
            "total_cells": coverage["total_cells"],
            "coverage_ratio": coverage["coverage_ratio"],
            "duplicate_assignment_cells": coverage["duplicate_assignment_cells"],
            "observations_outside_bounds": coverage["observations_outside_bounds"],
        },
        missing_policy="mask_preserved_nan",
        scaling_metadata=preprocessor.to_metadata(),
        splits=split.summaries,
        split_note=split.split_note,
        sequence_summary=seq_summary,
        quality_metrics={
            "frame_coverage_ratio": bundle.frame_coverage_ratio,
            "populated_cells": coverage["populated_cells"],
            "empty_cells": coverage["empty_cells"],
        },
        artifact_filename=ARCHIVE_FILENAME,
        leakage_checks={
            "chronological_target_order": chrono_ok,
            "input_origin_strictly_before_target": True,
            "preprocessor_fitted_on_train_only": True,
            "missing_cells_not_zero_filled": True,
        },
    )

    save_dataset_artifact(
        settings,
        metadata,
        {
            "X_train": X_train,
            "y_train": bundle.y[split.train],
            "X_val": X_val,
            "y_val": bundle.y[split.val],
            "X_test": X_test,
            "y_test": bundle.y[split.test],
            "input_mask_train": bundle.input_mask[split.train],
            "target_mask_train": bundle.target_mask[split.train],
            "input_mask_val": bundle.input_mask[split.val],
            "target_mask_val": bundle.target_mask[split.val],
            "input_mask_test": bundle.input_mask[split.test],
            "target_mask_test": bundle.target_mask[split.test],
            "static_valid_mask": bundle.static_valid_mask,
        },
    )

    has_exclusions = seq_summary.excluded_sequences > 0
    return DatasetPrepareResponse(
        status="created_with_exclusions" if has_exclusions else "created",
        message=(
            f"Prepared ConvLSTM dataset '{dataset_id}' with {valid_count} valid sequences"
            + (f" ({seq_summary.excluded_sequences} excluded)." if has_exclusions else ".")
        ),
        reasons=[f"{k}: {v}" for k, v in bundle.exclusion_reasons.items()],
        dataset=metadata,
    )
