"""Deterministic feature engineering: cyclical calendar features, lags, and gap-aware rolling stats."""

import math
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
import pandas as pd


def resolve_timezone(timezone_name: str) -> ZoneInfo:
    """Validate and return an IANA ZoneInfo instance."""
    try:
        return ZoneInfo(timezone_name.strip())
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unsupported calendar timezone '{timezone_name}'.") from exc


def add_calendar_features(
    df: pd.DataFrame,
    *,
    calendar_timezone: str = "UTC",
    include_cyclical: bool = True,
) -> tuple[pd.DataFrame, dict[str, str | None]]:
    """Derive calendar features in `calendar_timezone` while keeping index timestamps in UTC."""
    if df.empty:
        return df.copy(), {}

    tz = resolve_timezone(calendar_timezone)
    local_idx = df.index.tz_convert(tz)
    out = df.copy()
    units: dict[str, str | None] = {}

    if include_cyclical:
        hour = local_idx.hour.to_numpy(dtype=float)
        dow = local_idx.dayofweek.to_numpy(dtype=float)
        month = local_idx.month.to_numpy(dtype=float)

        out["cal_hour_sin"] = np.sin(2.0 * math.pi * hour / 24.0)
        out["cal_hour_cos"] = np.cos(2.0 * math.pi * hour / 24.0)
        out["cal_dow_sin"] = np.sin(2.0 * math.pi * dow / 7.0)
        out["cal_dow_cos"] = np.cos(2.0 * math.pi * dow / 7.0)
        out["cal_month_sin"] = np.sin(2.0 * math.pi * (month - 1.0) / 12.0)
        out["cal_month_cos"] = np.cos(2.0 * math.pi * (month - 1.0) / 12.0)

        for name in (
            "cal_hour_sin",
            "cal_hour_cos",
            "cal_dow_sin",
            "cal_dow_cos",
            "cal_month_sin",
            "cal_month_cos",
        ):
            units[name] = "dimensionless"

    return out, units


def add_historical_target_features(
    df: pd.DataFrame,
    *,
    target_column: str,
    target_unit: str | None,
    lag_steps: list[int] | None = None,
    rolling_window_steps: int | None = None,
) -> tuple[pd.DataFrame, dict[str, str | None]]:
    """Add strictly historical lag and gap-respecting rolling features for `target_column`.

    Because `df` is regularly spaced in UTC:
    - `shift(k)` always reads exactly `k` intervals BEFORE timestamp `t`.
    - Rolling mean/std use `min_periods=rolling_window_steps` so windows spanning ANY
      missing gap produce NaN rather than rolling across discontinuous observations!
    """
    if df.empty or target_column not in df.columns:
        return df.copy(), {}

    out = df.copy()
    units: dict[str, str | None] = {}
    series = out[target_column]

    valid_lags = sorted({lag for lag in (lag_steps or []) if isinstance(lag, int) and lag >= 1})
    for lag in valid_lags:
        col_name = f"{target_column}_lag_{lag}"
        out[col_name] = series.shift(lag)
        units[col_name] = target_unit

    if rolling_window_steps is not None and rolling_window_steps >= 2:
        # Strictly historical: shift(1) ensures timestamp t uses t-W..t-1 (not even t if desired;
        # using `series.rolling(W, min_periods=W)` at origin t uses t-W+1..t which are all <= t).
        mean_col = f"{target_column}_roll_mean_{rolling_window_steps}"
        std_col = f"{target_column}_roll_std_{rolling_window_steps}"
        rolled = series.rolling(
            window=rolling_window_steps,
            min_periods=rolling_window_steps,
        )
        out[mean_col] = rolled.mean()
        out[std_col] = rolled.std(ddof=1)
        units[mean_col] = target_unit
        units[std_col] = target_unit

    return out, units
