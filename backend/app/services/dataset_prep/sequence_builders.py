"""Sequence builders for station-level LSTM and spatial-temporal ConvLSTM datasets."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd

from app.api.schemas.data_pipeline import NormalizedObservation
from app.api.schemas.datasets import MissingPolicy, TargetMode
from app.services.dataset_prep.spatial_matching import SpatialGridSpec, is_valid_coord_pair


def _to_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


@dataclass
class LstmSequenceBundle:
    X: np.ndarray  # [N, L, F]
    y: np.ndarray  # [N] or [N, H]
    input_start_timestamps: list[datetime]
    origin_timestamps: list[datetime]
    target_timestamps: list[datetime]  # final target ts per sample (used for split assignment)
    feature_names: list[str]
    candidate_count: int
    exclusion_reasons: dict[str, int]


def build_lstm_sequences(
    df: pd.DataFrame,
    *,
    target_column: str,
    feature_columns: list[str],
    lookback_steps: int,
    forecast_horizon_steps: int,
    target_mode: TargetMode = "single_step",
    missing_policy: MissingPolicy = "drop_incomplete",
    min_feature_completeness: float = 0.8,
) -> LstmSequenceBundle:
    """Construct leakage-free LSTM sequences from a regularly spaced UTC DataFrame.

    Indexing guarantee:
    - Input window `X[i]` spans indices `[t - L + 1, ..., t]` (inclusive).
    - Target `y[i]` is `t + H` (single_step) or `[t + 1, ..., t + H]` (multi_step).
    - Target timestamps are strictly `> t` — zero target leakage into input windows.
    """
    n_rows = len(df)
    n_features = len(feature_columns)
    exclusions: dict[str, int] = defaultdict(int)

    if target_column not in df.columns or n_features == 0:
        return LstmSequenceBundle(
            X=np.empty((0, lookback_steps, n_features), dtype=np.float32),
            y=np.empty((0,) if target_mode == "single_step" else (0, forecast_horizon_steps), dtype=np.float32),
            input_start_timestamps=[],
            origin_timestamps=[],
            target_timestamps=[],
            feature_names=list(feature_columns),
            candidate_count=0,
            exclusion_reasons={"missing_target_or_features": 1},
        )

    feat_matrix = df[feature_columns].to_numpy(dtype=np.float64)
    target_vec = df[target_column].to_numpy(dtype=np.float64)
    timestamps = [ts.to_pydatetime().astimezone(timezone.utc) for ts in df.index]

    X_list: list[np.ndarray] = []
    y_list: list[Any] = []
    in_starts: list[datetime] = []
    origins: list[datetime] = []
    targets: list[datetime] = []

    candidate_count = 0
    first_origin = lookback_steps - 1
    last_origin = n_rows - forecast_horizon_steps - 1

    for origin_idx in range(first_origin, last_origin + 1):
        candidate_count += 1
        start_idx = origin_idx - lookback_steps + 1
        x_win = feat_matrix[start_idx : origin_idx + 1]

        if target_mode == "single_step":
            target_idx = origin_idx + forecast_horizon_steps
            y_val = target_vec[target_idx]
            if not np.isfinite(y_val):
                exclusions["missing_target"] += 1
                continue
            final_target_ts = timestamps[target_idx]
        else:
            t_slice = target_vec[origin_idx + 1 : origin_idx + 1 + forecast_horizon_steps]
            if not np.all(np.isfinite(t_slice)):
                exclusions["missing_target"] += 1
                continue
            y_val = t_slice.astype(np.float32)
            final_target_ts = timestamps[origin_idx + forecast_horizon_steps]

        finite_ratio = float(np.isfinite(x_win).mean()) if x_win.size else 0.0
        if missing_policy == "drop_incomplete" and finite_ratio < 1.0:
            exclusions["incomplete_input_window"] += 1
            continue
        if finite_ratio < min_feature_completeness:
            exclusions["below_min_completeness"] += 1
            continue

        X_list.append(x_win.astype(np.float32))
        y_list.append(np.float32(y_val) if target_mode == "single_step" else y_val)
        in_starts.append(timestamps[start_idx])
        origins.append(timestamps[origin_idx])
        targets.append(final_target_ts)

    if not X_list:
        empty_y_shape = (0,) if target_mode == "single_step" else (0, forecast_horizon_steps)
        return LstmSequenceBundle(
            X=np.empty((0, lookback_steps, n_features), dtype=np.float32),
            y=np.empty(empty_y_shape, dtype=np.float32),
            input_start_timestamps=[],
            origin_timestamps=[],
            target_timestamps=[],
            feature_names=list(feature_columns),
            candidate_count=candidate_count,
            exclusion_reasons=dict(exclusions),
        )

    return LstmSequenceBundle(
        X=np.stack(X_list, axis=0),
        y=np.stack(y_list, axis=0) if target_mode == "multi_step" else np.array(y_list, dtype=np.float32),
        input_start_timestamps=in_starts,
        origin_timestamps=origins,
        target_timestamps=targets,
        feature_names=list(feature_columns),
        candidate_count=candidate_count,
        exclusion_reasons=dict(exclusions),
    )


@dataclass
class ConvLstmSequenceBundle:
    X: np.ndarray  # [N, T, H, W, C] — missing cells are NaN (never zero-filled!)
    y: np.ndarray  # [N, H, W] — target pollutant grid frame (NaN where unobserved)
    input_mask: np.ndarray  # [N, T, H, W, C] bool — True where genuinely observed
    target_mask: np.ndarray  # [N, H, W] bool — True where target cell genuinely observed
    static_valid_mask: np.ndarray  # [H, W] bool
    input_start_timestamps: list[datetime]
    origin_timestamps: list[datetime]
    target_timestamps: list[datetime]
    channel_names: list[str]
    channel_units: dict[str, str | None]
    candidate_count: int
    exclusion_reasons: dict[str, int]
    frame_coverage_ratio: float


def build_convlstm_sequences(
    pollutant_observations: list[NormalizedObservation],
    *,
    grid: SpatialGridSpec,
    target_parameter: str,
    pollutant_channels: list[str] | None = None,
    meteorology_observations: list[NormalizedObservation] | None = None,
    meteorology_channels: list[str] | None = None,
    sampling_interval_minutes: int = 60,
    lookback_frames: int = 6,
    forecast_horizon_frames: int = 1,
    min_populated_cells: int = 4,
) -> ConvLstmSequenceBundle:
    """Build spatial-temporal ConvLSTM grid tensors without fabricating unobserved cells.

    Missing cells remain `NaN` with explicit boolean masks — never replaced with 0.0.
    """
    target_code = target_parameter.strip().lower()
    p_channels = [target_code]
    for p in pollutant_channels or []:
        c = p.strip().lower()
        if c and c != target_code and c not in p_channels:
            p_channels.append(c)

    m_channels: list[str] = []
    if meteorology_observations:
        requested_m = (
            [m.strip().upper() for m in meteorology_channels if m.strip()]
            if meteorology_channels
            else sorted({o.parameter.strip().upper() for o in meteorology_observations})
        )
        for m in requested_m:
            if m not in m_channels:
                m_channels.append(m)

    channel_names = [f"aq_{c}" for c in p_channels] + [f"wx_{m.lower()}_daily" for m in m_channels]
    channel_units: dict[str, str | None] = {}
    channel_index = {name: idx for idx, name in enumerate(channel_names)}

    exclusions: dict[str, int] = defaultdict(int)
    valid_aq = [
        o
        for o in pollutant_observations
        if o.parameter.strip().lower() in p_channels
        and is_valid_coord_pair(o.latitude, o.longitude)
        and grid.coord_to_cell(o.latitude, o.longitude) is not None  # type: ignore[arg-type]
    ]

    if not valid_aq:
        return ConvLstmSequenceBundle(
            X=np.empty((0, lookback_frames, grid.height, grid.width, len(channel_names)), dtype=np.float32),
            y=np.empty((0, grid.height, grid.width), dtype=np.float32),
            input_mask=np.empty((0, lookback_frames, grid.height, grid.width, len(channel_names)), dtype=bool),
            target_mask=np.empty((0, grid.height, grid.width), dtype=bool),
            static_valid_mask=np.zeros((grid.height, grid.width), dtype=bool),
            input_start_timestamps=[],
            origin_timestamps=[],
            target_timestamps=[],
            channel_names=channel_names,
            channel_units=channel_units,
            candidate_count=0,
            exclusion_reasons={"no_in_bounds_station_observations": 1},
            frame_coverage_ratio=0.0,
        )

    # Check unit consistency per pollutant channel.
    for obs in valid_aq:
        cname = f"aq_{obs.parameter.strip().lower()}"
        if cname in channel_units and channel_units[cname] != obs.unit:
            raise ValueError(
                f"Incompatible units for ConvLSTM channel '{cname}': "
                f"'{channel_units[cname]}' vs '{obs.unit}'."
            )
        channel_units[cname] = obs.unit

    freq = f"{sampling_interval_minutes}min"
    buckets: dict[datetime, dict[tuple[int, int, int], list[float]]] = defaultdict(lambda: defaultdict(list))
    static_mask = np.zeros((grid.height, grid.width), dtype=bool)

    for obs in valid_aq:
        ts_utc = _to_utc(obs.observed_at_utc)
        bucket_ts = pd.Timestamp(ts_utc).floor(freq).to_pydatetime().astimezone(timezone.utc)
        row, col = grid.coord_to_cell(obs.latitude, obs.longitude)  # type: ignore[misc, arg-type]
        ch = channel_index[f"aq_{obs.parameter.strip().lower()}"]
        buckets[bucket_ts][(row, col, ch)].append(float(obs.value))
        static_mask[row, col] = True

    # Build daily weather lookup mapped to cells using previous completed day (lag=1) to prevent leakage.
    daily_wx: dict[tuple[str, int, int, int], list[float]] = defaultdict(list)
    if meteorology_observations and m_channels:
        for obs in meteorology_observations:
            code = obs.parameter.strip().upper()
            if code not in m_channels or not is_valid_coord_pair(obs.latitude, obs.longitude):
                continue
            cell = grid.coord_to_cell(obs.latitude, obs.longitude)  # type: ignore[arg-type]
            if cell is None:
                continue
            cname = f"wx_{code.lower()}_daily"
            if cname in channel_units and channel_units[cname] != obs.unit:
                raise ValueError(
                    f"Incompatible units for ConvLSTM channel '{cname}': "
                    f"'{channel_units[cname]}' vs '{obs.unit}'."
                )
            channel_units[cname] = obs.unit
            day_str = _to_utc(obs.observed_at_utc).date().isoformat()
            daily_wx[(day_str, cell[0], cell[1], channel_index[cname])].append(float(obs.value))

    min_ts = min(buckets.keys())
    max_ts = max(buckets.keys())
    frame_times = [
        ts.to_pydatetime().astimezone(timezone.utc)
        for ts in pd.date_range(start=min_ts, end=max_ts, freq=freq, tz="UTC")
    ]

    n_frames = len(frame_times)
    n_channels = len(channel_names)
    frames = np.full((n_frames, grid.height, grid.width, n_channels), np.nan, dtype=np.float32)

    for t_idx, f_ts in enumerate(frame_times):
        for (r, c, ch), vals in buckets.get(f_ts, {}).items():
            frames[t_idx, r, c, ch] = float(np.mean(vals))
        if daily_wx:
            prev_day = (pd.Timestamp(f_ts) - pd.Timedelta(days=1)).date().isoformat()
            for r in range(grid.height):
                for c in range(grid.width):
                    for m_code in m_channels:
                        ch = channel_index[f"wx_{m_code.lower()}_daily"]
                        vals = daily_wx.get((prev_day, r, c, ch))
                        if vals:
                            frames[t_idx, r, c, ch] = float(np.mean(vals))

    target_ch = channel_index[f"aq_{target_code}"]
    X_list, y_list, in_mask_list, t_mask_list = [], [], [], []
    in_starts, origins, targets = [], [], []
    candidate_count = 0

    for origin_idx in range(lookback_frames - 1, n_frames - forecast_horizon_frames):
        candidate_count += 1
        target_idx = origin_idx + forecast_horizon_frames
        target_frame = frames[target_idx, :, :, target_ch]
        t_mask = np.isfinite(target_frame)
        if int(t_mask.sum()) < min_populated_cells:
            exclusions["sparse_target_frame"] += 1
            continue

        x_seq = frames[origin_idx - lookback_frames + 1 : origin_idx + 1]
        in_mask = np.isfinite(x_seq)
        # Require at least one observed cell in the input sequence for the target channel.
        if int(in_mask[:, :, :, target_ch].sum()) == 0:
            exclusions["empty_input_sequence"] += 1
            continue

        X_list.append(x_seq)
        y_list.append(target_frame)
        in_mask_list.append(in_mask)
        t_mask_list.append(t_mask)
        in_starts.append(frame_times[origin_idx - lookback_frames + 1])
        origins.append(frame_times[origin_idx])
        targets.append(frame_times[target_idx])

    valid_cells_total = int(static_mask.sum())
    grid_total = grid.height * grid.width
    coverage_ratio = round(valid_cells_total / grid_total, 4) if grid_total else 0.0

    if not X_list:
        return ConvLstmSequenceBundle(
            X=np.empty((0, lookback_frames, grid.height, grid.width, n_channels), dtype=np.float32),
            y=np.empty((0, grid.height, grid.width), dtype=np.float32),
            input_mask=np.empty((0, lookback_frames, grid.height, grid.width, n_channels), dtype=bool),
            target_mask=np.empty((0, grid.height, grid.width), dtype=bool),
            static_valid_mask=static_mask,
            input_start_timestamps=[],
            origin_timestamps=[],
            target_timestamps=[],
            channel_names=channel_names,
            channel_units=channel_units,
            candidate_count=candidate_count,
            exclusion_reasons=dict(exclusions),
            frame_coverage_ratio=coverage_ratio,
        )

    return ConvLstmSequenceBundle(
        X=np.stack(X_list, axis=0),
        y=np.stack(y_list, axis=0),
        input_mask=np.stack(in_mask_list, axis=0),
        target_mask=np.stack(t_mask_list, axis=0),
        static_valid_mask=static_mask,
        input_start_timestamps=in_starts,
        origin_timestamps=origins,
        target_timestamps=targets,
        channel_names=channel_names,
        channel_units=channel_units,
        candidate_count=candidate_count,
        exclusion_reasons=dict(exclusions),
        frame_coverage_ratio=coverage_ratio,
    )
