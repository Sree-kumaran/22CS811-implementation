"""Temporal normalization, resampling, missing-data policy, and leakage-aware daily weather alignment."""

from datetime import datetime, timedelta, timezone
from typing import Literal

import numpy as np
import pandas as pd

from app.api.schemas.data_pipeline import NormalizedObservation

MissingPolicy = Literal["preserve", "drop_incomplete", "bounded_linear"]


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def deduplicate_and_sort(
    observations: list[NormalizedObservation],
) -> list[NormalizedObservation]:
    """Deduplicate by `dedup_key` (first occurrence wins) and sort chronologically in UTC."""
    seen: set[str] = set()
    unique: list[NormalizedObservation] = []
    for obs in observations:
        if obs.dedup_key in seen:
            continue
        seen.add(obs.dedup_key)
        unique.append(obs)
    unique.sort(key=lambda item: _to_utc(item.observed_at_utc))
    return unique


def build_aligned_station_frame(
    observations: list[NormalizedObservation],
    *,
    target_parameter: str,
    feature_parameters: list[str] | None = None,
    sampling_interval_minutes: int = 60,
    missing_policy: MissingPolicy = "drop_incomplete",
    max_interpolation_gap_steps: int = 2,
) -> tuple[pd.DataFrame, dict[str, str | None], dict[str, int]]:
    """Build a regularly sampled UTC DataFrame for a single station's pollutant series.

    Strictly rejects incompatible units for the same parameter instead of mixing them.
    Returns `(aligned_df, feature_units, exclusion_stats)`.
    """
    target_code = target_parameter.strip().lower()
    requested_params = [target_code]
    for p in feature_parameters or []:
        code = p.strip().lower()
        if code and code != target_code and code not in requested_params:
            requested_params.append(code)

    deduped = deduplicate_and_sort(observations)
    filtered = [obs for obs in deduped if obs.parameter.strip().lower() in requested_params]

    if not filtered:
        return pd.DataFrame(), {}, {"no_matching_observations": 1}

    # Check unit consistency per parameter (reject mixed units).
    units_by_param: dict[str, str | None] = {}
    for obs in filtered:
        code = obs.parameter.strip().lower()
        if code in units_by_param and units_by_param[code] != obs.unit:
            raise ValueError(
                f"Incompatible units detected for parameter '{code}': "
                f"'{units_by_param[code]}' vs '{obs.unit}'."
            )
        units_by_param[code] = obs.unit

    rows = [
        {
            "observed_at_utc": _to_utc(obs.observed_at_utc),
            "parameter": obs.parameter.strip().lower(),
            "value": float(obs.value),
        }
        for obs in filtered
    ]
    raw_df = pd.DataFrame(rows)
    freq = f"{sampling_interval_minutes}min"
    raw_df["bucket_utc"] = raw_df["observed_at_utc"].dt.floor(freq)

    # Mean inside each fixed UTC bucket (never mixes units because validated above).
    pivoted = (
        raw_df.pivot_table(
            index="bucket_utc",
            columns="parameter",
            values="value",
            aggfunc="mean",
        )
        .sort_index()
    )

    # Construct complete regular UTC index spanning first -> last bucket.
    full_index = pd.date_range(
        start=pivoted.index.min(),
        end=pivoted.index.max(),
        freq=freq,
        tz="UTC",
    )
    aligned = pivoted.reindex(full_index)
    aligned.index.name = "observed_at_utc"

    exclusion_stats: dict[str, int] = {}
    feature_units: dict[str, str | None] = {}

    for col in aligned.columns:
        feature_units[col] = units_by_param.get(col)
        # Preserve original missingness mask BEFORE any optional bounded interpolation.
        aligned[f"{col}__is_missing"] = aligned[col].isna().astype(float)

    if missing_policy == "bounded_linear" and max_interpolation_gap_steps > 0:
        for col in list(units_by_param.keys()):
            if col not in aligned.columns:
                continue
            # Never fill the target column — only feature columns may be interpolated!
            if col == target_code:
                continue
            before_na = int(aligned[col].isna().sum())
            # Interpolate ONLY interior gaps up to max_interpolation_gap_steps (no extrapolation).
            aligned[col] = aligned[col].interpolate(
                method="linear",
                limit=max_interpolation_gap_steps,
                limit_area="inside",
            )
            filled = before_na - int(aligned[col].isna().sum())
            if filled > 0:
                exclusion_stats[f"bounded_interpolated_{col}"] = filled

    # Count missing target rows (never filled!).
    if target_code in aligned.columns:
        missing_targets = int(aligned[target_code].isna().sum())
        if missing_targets > 0:
            exclusion_stats["missing_target_timestamps"] = missing_targets

    return aligned, feature_units, exclusion_stats


def attach_daily_weather_features(
    station_df: pd.DataFrame,
    matched_weather_records: list[NormalizedObservation],
    *,
    meteorology_parameters: list[str] | None = None,
    allow_future_weather_features: bool = False,
) -> tuple[pd.DataFrame, dict[str, str | None], dict[str, object]]:
    """Attach NASA POWER daily gridded meteorology to station timestamps honestly.

    Leakage rule:
    - By default (`allow_future_weather_features=False`), a station timestamp on UTC date `d`
      receives ONLY the previous completed day's (`d - 1`) NASA POWER daily value so no
      future/end-of-day weather information leaks into prediction origin `t`.
    - Adds explicit `<PARAM>__is_missing` masks and never claims hourly resolution.
    """
    if station_df.empty or not matched_weather_records:
        return station_df.copy(), {}, {"attached": False, "leakage_safe_lag_days": 1}

    df = station_df.copy()
    deduped = deduplicate_and_sort(matched_weather_records)
    allowed_codes = (
        {p.strip().upper() for p in meteorology_parameters if p.strip()}
        if meteorology_parameters
        else {obs.parameter.strip().upper() for obs in deduped}
    )

    daily_values: dict[tuple[str, str], list[float]] = {}
    units_by_code: dict[str, str | None] = {}
    for obs in deduped:
        code = obs.parameter.strip().upper()
        if code not in allowed_codes:
            continue
        if code in units_by_code and units_by_code[code] != obs.unit:
            raise ValueError(
                f"Incompatible meteorological units for '{code}': "
                f"'{units_by_code[code]}' vs '{obs.unit}'."
            )
        units_by_code[code] = obs.unit
        day_str = _to_utc(obs.observed_at_utc).date().isoformat()
        daily_values.setdefault((day_str, code), []).append(float(obs.value))

    lag_days = 0 if allow_future_weather_features else 1
    meta_units: dict[str, str | None] = {}
    for code in sorted(units_by_code.keys()):
        col_name = f"wx_{code.lower()}_daily"
        vals = []
        for ts in df.index:
            lookup_day = (ts.to_pydatetime().astimezone(timezone.utc).date() - timedelta(days=lag_days)).isoformat()
            bucket = daily_values.get((lookup_day, code))
            vals.append(float(np.mean(bucket)) if bucket else np.nan)
        df[col_name] = vals
        df[f"{col_name}__is_missing"] = df[col_name].isna().astype(float)
        meta_units[col_name] = units_by_code[code]

    alignment_meta = {
        "attached": bool(meta_units),
        "source_temporal_resolution": "daily",
        "spatial_representation": "gridded_regional",
        "leakage_safe_lag_days": lag_days,
        "allow_future_weather_features": allow_future_weather_features,
    }
    return df, meta_units, alignment_meta
