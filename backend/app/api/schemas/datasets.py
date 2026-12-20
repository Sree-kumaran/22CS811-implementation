"""Pydantic schemas for dataset readiness, preparation configs, metadata, and versioning."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

MissingPolicy = Literal["preserve", "drop_incomplete", "bounded_linear"]
TargetMode = Literal["single_step", "multi_step"]
DatasetKind = Literal["lstm", "convlstm"]
ReadinessState = Literal["ready", "insufficient_data"]


class ParameterAvailability(BaseModel):
    parameter: str
    unit: str | None = None
    data_classification: str
    record_count: int
    distinct_spatial_ids: int
    earliest_utc: datetime | None = None
    latest_utc: datetime | None = None
    distinct_days: int
    median_interval_minutes: float | None = None
    missing_value_count: int = 0


class SpatialCoverageSummary(BaseModel):
    air_quality_stations: int
    meteorology_grid_points: int
    bounding_box: dict[str, float] | None = None
    coordinate_sample: list[dict[str, Any]] = Field(default_factory=list)


class ModelReadinessStatus(BaseModel):
    model_type: DatasetKind
    feasible: bool
    status: ReadinessState
    reasons: list[str] = Field(default_factory=list)
    requirements: dict[str, Any] = Field(default_factory=dict)


class DatasetReadinessResponse(BaseModel):
    """Read-only audit report assessing real MongoDB data readiness."""

    evaluated_at_utc: datetime
    database_connected: bool
    database_detail: str
    air_quality_raw_count: int = 0
    meteorology_raw_count: int = 0
    aggregates_count: int = 0
    ingestion_runs_count: int = 0
    active_window_air_quality_count: int = 0
    active_window_meteorology_count: int = 0
    distinct_providers: list[str] = Field(default_factory=list)
    distinct_stations: list[str] = Field(default_factory=list)
    earliest_utc: datetime | None = None
    latest_utc: datetime | None = None
    distinct_days: int = 0
    air_quality_parameters: list[ParameterAvailability] = Field(default_factory=list)
    meteorology_parameters: list[ParameterAvailability] = Field(default_factory=list)
    spatial_coverage: SpatialCoverageSummary
    retention_policy_hours: int
    aggregate_retention_days: int
    retention_policy_note: str
    lstm_readiness: ModelReadinessStatus
    convlstm_readiness: ModelReadinessStatus


class LstmPrepareRequest(BaseModel):
    """Validated configuration for building an LSTM station-level dataset."""

    spatial_id: str = Field(..., min_length=1, description="OpenAQ spatial_id (e.g., openaq_loc_13).")
    target_parameter: str = Field(..., min_length=1, description="Target pollutant code (e.g., pm25).")
    feature_parameters: list[str] | None = Field(
        default=None,
        description="Optional extra pollutant feature codes available at this station.",
    )
    meteorology_parameters: list[str] | None = Field(
        default=None,
        description="Optional NASA POWER daily parameters (e.g., T2M, RH2M).",
    )
    sampling_interval_minutes: int = Field(default=60, ge=5, le=1440)
    lookback_steps: int = Field(default=12, ge=2, le=168)
    forecast_horizon_steps: int = Field(default=1, ge=1, le=48)
    target_mode: TargetMode = "single_step"
    max_weather_distance_km: float = Field(default=75.0, gt=0, le=500)
    calendar_timezone: str = Field(default="UTC", min_length=1)
    include_cyclical_time: bool = True
    lag_steps: list[int] = Field(default_factory=lambda: [1, 3])
    rolling_window_steps: int | None = Field(default=3, ge=2, le=48)
    missing_policy: MissingPolicy = "drop_incomplete"
    max_interpolation_gap_steps: int = Field(default=2, ge=0, le=6)
    min_feature_completeness: float = Field(default=0.8, gt=0.0, le=1.0)
    min_valid_sequences: int = Field(default=10, ge=3, le=10000)
    train_ratio: float = Field(default=0.7, gt=0.1, lt=0.9)
    val_ratio: float = Field(default=0.15, gt=0.05, lt=0.5)
    allow_future_weather_features: bool = False
    version_tag: str = Field(default="v1", min_length=1, max_length=32)


class ConvLstmPrepareRequest(BaseModel):
    """Validated configuration for building a ConvLSTM gridded spatial-temporal dataset."""

    target_parameter: str = Field(..., min_length=1, description="Target pollutant channel (e.g., pm25).")
    pollutant_channels: list[str] | None = None
    meteorology_channels: list[str] | None = None
    lat_min: float | None = Field(default=None, ge=-90, le=90)
    lat_max: float | None = Field(default=None, ge=-90, le=90)
    lon_min: float | None = Field(default=None, ge=-180, le=180)
    lon_max: float | None = Field(default=None, ge=-180, le=180)
    grid_resolution_deg: float = Field(default=0.5, ge=0.05, le=5.0)
    sampling_interval_minutes: int = Field(default=60, ge=15, le=1440)
    lookback_frames: int = Field(default=6, ge=2, le=72)
    forecast_horizon_frames: int = Field(default=1, ge=1, le=24)
    min_populated_cells: int = Field(default=4, ge=2, le=1000)
    min_valid_sequences: int = Field(default=5, ge=3, le=5000)
    train_ratio: float = Field(default=0.7, gt=0.1, lt=0.9)
    val_ratio: float = Field(default=0.15, gt=0.05, lt=0.5)
    version_tag: str = Field(default="v1", min_length=1, max_length=32)


class SplitSummary(BaseModel):
    partition: Literal["train", "val", "test"]
    sample_count: int
    first_target_utc: datetime | None = None
    last_target_utc: datetime | None = None
    first_input_utc: datetime | None = None
    last_input_utc: datetime | None = None


class TargetStats(BaseModel):
    count: int
    mean: float | None = None
    std: float | None = None
    min_value: float | None = None
    max_value: float | None = None


class SequenceSummary(BaseModel):
    candidate_sequences: int
    valid_sequences: int
    excluded_sequences: int
    exclusion_reasons: dict[str, int] = Field(default_factory=dict)
    target_stats: TargetStats
    date_range_start_utc: datetime | None = None
    date_range_end_utc: datetime | None = None
    distinct_stations: int = 0
    input_shape: list[int] = Field(default_factory=list)
    target_shape: list[int] = Field(default_factory=list)


class ScalerMetadata(BaseModel):
    fitted_on_partition: Literal["train"] = "train"
    method: str = "zscore_standardization"
    feature_names: list[str]
    means: list[float]
    stds: list[float]
    imputer_medians: list[float]


class DatasetMetadata(BaseModel):
    """Canonical reproducible manifest stored with every derived dataset version."""

    dataset_id: str
    dataset_kind: DatasetKind
    version_tag: str
    config_hash: str
    generated_at_utc: datetime
    source_providers: list[str]
    source_collections: list[str]
    source_date_start_utc: datetime | None = None
    source_date_end_utc: datetime | None = None
    target_definition: str
    target_unit: str | None = None
    feature_names: list[str]
    feature_units: dict[str, str | None]
    temporal_config: dict[str, Any]
    spatial_config: dict[str, Any] | None = None
    missing_policy: str
    scaling_metadata: ScalerMetadata | None = None
    splits: list[SplitSummary] = Field(default_factory=list)
    split_note: str
    sequence_summary: SequenceSummary
    quality_metrics: dict[str, Any] = Field(default_factory=dict)
    artifact_filename: str | None = None
    leakage_checks: dict[str, bool] = Field(default_factory=dict)
    code_version: str = "increment-05"


class DatasetPrepareResponse(BaseModel):
    """Structured response for LSTM and ConvLSTM dataset preparation endpoints."""

    status: Literal["created", "created_with_exclusions", "insufficient_data"]
    message: str
    reasons: list[str] = Field(default_factory=list)
    dataset: DatasetMetadata | None = None


class DatasetSummaryItem(BaseModel):
    dataset_id: str
    dataset_kind: DatasetKind
    version_tag: str
    generated_at_utc: datetime
    target_definition: str
    valid_sequences: int
    input_shape: list[int]
    splits: list[SplitSummary]


class DatasetListResponse(BaseModel):
    count: int
    datasets: list[DatasetSummaryItem]
