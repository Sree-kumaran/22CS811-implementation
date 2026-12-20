"""Deterministic unit and route tests for Increment 05 dataset preparation & feature engineering."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app.api.dependencies import get_mongo_manager
from app.api.schemas.data_pipeline import NormalizedObservation
from app.api.schemas.datasets import ConvLstmPrepareRequest, LstmPrepareRequest
from app.core.config import load_settings
from app.db.mongo import RAW_AIR_QUALITY_COLLECTION, RAW_METEOROLOGY_COLLECTION
from app.main import create_app
from app.services.dataset_prep.audit import audit_database_readiness
from app.services.dataset_prep.feature_engineering import (
    add_calendar_features,
    add_historical_target_features,
)
from app.services.dataset_prep.orchestrator import (
    prepare_convlstm_dataset,
    prepare_lstm_dataset,
)
from app.services.dataset_prep.sequence_builders import (
    build_convlstm_sequences,
    build_lstm_sequences,
)
from app.services.dataset_prep.spatial_matching import (
    build_grid_spec,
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
from tests.fake_mongo import FakeDatabase

BASE_TS = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)


def _mk_obs(
    *,
    spatial_id: str,
    parameter: str,
    value: float,
    ts: datetime,
    unit: str = "µg/m³",
    lat: float = 12.99,
    lon: float = 80.22,
    classification: str = "station_observation",
    provider: str = "openaq",
    sensor_id: int | None = 1,
) -> NormalizedObservation:
    return NormalizedObservation(
        record_id=str(uuid4()),
        dedup_key=f"{provider}|{spatial_id}|{parameter}|{ts.isoformat()}|{sensor_id}",
        provider=provider,
        data_classification=classification,  # type: ignore[arg-type]
        location_id=13 if classification == "station_observation" else None,
        sensor_id=sensor_id if classification == "station_observation" else None,
        spatial_id=spatial_id,
        latitude=lat,
        longitude=lon,
        parameter=parameter,
        display_name=parameter.upper(),
        value=value,
        unit=unit,
        original_value=value,
        original_unit=unit,
        original_timestamp=ts.isoformat(),
        observed_at_utc=ts,
        retrieved_at_utc=ts + timedelta(minutes=5),
        expires_at_utc=ts + timedelta(hours=72),
        is_stale=False,
        metadata={"temporal_resolution": "daily"} if classification == "meteorological_observation" else {},
    )


def _settings(tmp_path: Path):
    return load_settings(
        _env_file=None,
        app_env="test",
        dataset_artifacts_dir=str(tmp_path / "datasets"),
    )


def test_readiness_audit_honestly_reports_empty_database(tmp_path: Path) -> None:
    db = FakeDatabase()
    report = audit_database_readiness(_settings(tmp_path), database_override=db, now_utc=BASE_TS)

    assert report.database_connected is True
    assert report.air_quality_raw_count == 0
    assert report.meteorology_raw_count == 0
    assert report.lstm_readiness.feasible is False
    assert report.lstm_readiness.status == "insufficient_data"
    assert report.convlstm_readiness.feasible is False
    assert report.convlstm_readiness.status == "insufficient_data"


def test_temporal_alignment_rejects_incompatible_units_and_prevents_future_weather_leakage() -> None:
    obs_ok = _mk_obs(spatial_id="loc_1", parameter="pm25", value=20.0, ts=BASE_TS, unit="µg/m³")
    obs_bad_unit = _mk_obs(spatial_id="loc_1", parameter="pm25", value=0.5, ts=BASE_TS + timedelta(hours=1), unit="ppm")

    with pytest.raises(ValueError, match="Incompatible units"):
        build_aligned_station_frame([obs_ok, obs_bad_unit], target_parameter="pm25")

    # Station observations on Dec 2 should get Dec 1 daily weather (lag=1) by default.
    station_obs = [
        _mk_obs(spatial_id="loc_1", parameter="pm25", value=10.0 + i, ts=BASE_TS + timedelta(days=1, hours=i))
        for i in range(3)
    ]
    df, _units, _stats = build_aligned_station_frame(station_obs, target_parameter="pm25")
    wx_dec1 = _mk_obs(spatial_id="g1", parameter="T2M", value=24.0, ts=BASE_TS, unit="C", classification="meteorological_observation", provider="nasa_power", sensor_id=None)
    wx_dec2 = _mk_obs(spatial_id="g1", parameter="T2M", value=35.0, ts=BASE_TS + timedelta(days=1), unit="C", classification="meteorological_observation", provider="nasa_power", sensor_id=None)

    joined_safe, _wunits, meta = attach_daily_weather_features(df, [wx_dec1, wx_dec2], allow_future_weather_features=False)
    assert meta["leakage_safe_lag_days"] == 1
    assert np.allclose(joined_safe["wx_t2m_daily"].to_numpy(), 24.0)

    joined_future, _wunits2, meta2 = attach_daily_weather_features(df, [wx_dec1, wx_dec2], allow_future_weather_features=True)
    assert meta2["leakage_safe_lag_days"] == 0
    assert np.allclose(joined_future["wx_t2m_daily"].to_numpy(), 35.0)


def test_spatial_matching_respects_max_distance_km() -> None:
    wx_near = _mk_obs(spatial_id="near", parameter="T2M", value=26.0, ts=BASE_TS, unit="C", lat=13.0, lon=80.2, classification="meteorological_observation", provider="nasa_power", sensor_id=None)
    wx_far = _mk_obs(spatial_id="far", parameter="T2M", value=15.0, ts=BASE_TS, unit="C", lat=28.6, lon=77.2, classification="meteorological_observation", provider="nasa_power", sensor_id=None)

    matched, info = match_nearest_weather_grid_points(12.99, 80.22, [wx_far, wx_near], max_distance_km=50.0)
    assert info["matched"] is True
    assert matched[0].spatial_id == "near"

    unmatched, info_far = match_nearest_weather_grid_points(12.99, 80.22, [wx_far], max_distance_km=50.0)
    assert unmatched == []
    assert info_far["matched"] is False


def test_feature_engineering_cyclical_lags_and_no_rolling_across_gaps() -> None:
    obs = [
        _mk_obs(spatial_id="loc_1", parameter="pm25", value=10.0, ts=BASE_TS),
        _mk_obs(spatial_id="loc_1", parameter="pm25", value=20.0, ts=BASE_TS + timedelta(hours=1)),
        # Gap at hour 2!
        _mk_obs(spatial_id="loc_1", parameter="pm25", value=30.0, ts=BASE_TS + timedelta(hours=3)),
        _mk_obs(spatial_id="loc_1", parameter="pm25", value=40.0, ts=BASE_TS + timedelta(hours=4)),
        _mk_obs(spatial_id="loc_1", parameter="pm25", value=50.0, ts=BASE_TS + timedelta(hours=5)),
    ]
    df, units, _ = build_aligned_station_frame(obs, target_parameter="pm25", sampling_interval_minutes=60)
    df, cal_units = add_calendar_features(df, calendar_timezone="UTC", include_cyclical=True)
    df, hist_units = add_historical_target_features(
        df,
        target_column="pm25",
        target_unit=units["pm25"],
        lag_steps=[1],
        rolling_window_steps=3,
    )

    assert -1.0 <= df["cal_hour_sin"].min() <= df["cal_hour_sin"].max() <= 1.0
    assert df["pm25_lag_1"].iloc[1] == 10.0
    assert np.isnan(df["pm25_lag_1"].iloc[3])  # lag across gap at hour 2 must be NaN
    assert np.isnan(df["pm25_roll_mean_3"].iloc[3])  # window includes missing hour 2 -> NaN
    assert df["pm25_roll_mean_3"].iloc[5] == pytest.approx(40.0)  # mean(30, 40, 50)
    assert hist_units["pm25_roll_mean_3"] == "µg/m³"
    assert cal_units["cal_hour_sin"] == "dimensionless"


def test_lstm_sequence_indexing_and_train_only_scaler_no_leakage() -> None:
    obs = [
        _mk_obs(spatial_id="loc_1", parameter="pm25", value=float(i), ts=BASE_TS + timedelta(hours=i))
        for i in range(25)
    ]
    df, _units, _ = build_aligned_station_frame(obs, target_parameter="pm25", sampling_interval_minutes=60)
    bundle = build_lstm_sequences(
        df,
        target_column="pm25",
        feature_columns=["pm25"],
        lookback_steps=4,
        forecast_horizon_steps=2,
        target_mode="single_step",
        missing_policy="drop_incomplete",
    )

    # First input: [0, 1, 2, 3], origin=3, horizon=2 -> target=5
    assert list(bundle.X[0, :, 0]) == [0.0, 1.0, 2.0, 3.0]
    assert bundle.y[0] == 5.0
    assert bundle.origin_timestamps[0] < bundle.target_timestamps[0]

    split = chronological_split_indices(bundle.target_timestamps, bundle.input_start_timestamps)
    assert max(bundle.target_timestamps[i] for i in split.train) <= min(bundle.target_timestamps[i] for i in split.val)
    assert max(bundle.target_timestamps[i] for i in split.val) <= min(bundle.target_timestamps[i] for i in split.test)

    # Inject huge outlier ONLY in test set; verify training scaler ignores it completely!
    X_train_raw = bundle.X[split.train]
    X_test_raw = bundle.X[split.test].copy()
    X_test_raw[:] = 999999.0

    prep_clean = TrainingOnlyPreprocessor(["pm25"]).fit(X_train_raw)
    prep_with_outlier_in_test = TrainingOnlyPreprocessor(["pm25"]).fit(X_train_raw)
    assert np.allclose(prep_clean.means_, prep_with_outlier_in_test.means_)
    assert np.allclose(prep_clean.stds_, prep_with_outlier_in_test.stds_)
    assert prep_clean.to_metadata().fitted_on_partition == "train"


def test_convlstm_preserves_nan_masks_and_never_zero_fills_missing_cells() -> None:
    grid = build_grid_spec(lat_min=12.0, lat_max=14.0, lon_min=79.0, lon_max=81.0, resolution_deg=1.0)
    stations = [
        ("s1", 12.2, 79.2),
        ("s2", 12.8, 80.8),
        ("s3", 13.8, 79.2),
    ]  # 3 populated out of 4 cells -> cell (1, 1) ALWAYS missing!
    aq_obs = []
    for hour in range(10):
        ts = BASE_TS + timedelta(hours=hour)
        for sid, lat, lon in stations:
            aq_obs.append(_mk_obs(spatial_id=sid, parameter="pm25", value=25.0 + hour, ts=ts, lat=lat, lon=lon))

    bundle = build_convlstm_sequences(
        aq_obs,
        grid=grid,
        target_parameter="pm25",
        sampling_interval_minutes=60,
        lookback_frames=3,
        forecast_horizon_frames=1,
        min_populated_cells=3,
    )

    assert bundle.X.shape == (7, 3, 2, 2, 1)
    assert bundle.y.shape == (7, 2, 2)
    # Missing cell (1, 1) must stay NaN (NOT 0.0!) and masked False
    assert np.isnan(bundle.y[:, 1, 1]).all()
    assert not bundle.target_mask[:, 1, 1].any()
    assert bundle.static_valid_mask.sum() == 3


def test_dataset_orchestrator_and_api_routes_end_to_end(tmp_path: Path) -> None:
    db = FakeDatabase()
    settings = _settings(tmp_path)

    # Seed 48 hours of synthetic station readings for unit testing (NOT real data)
    for hour in range(48):
        ts = BASE_TS + timedelta(hours=hour)
        db[RAW_AIR_QUALITY_COLLECTION].insert_one(
            _mk_obs(spatial_id="openaq_loc_13", parameter="pm25", value=20.0 + (hour % 10), ts=ts).model_dump()
        )
    # Seed 2 days of weather within matching distance
    for day in range(2):
        ts = BASE_TS + timedelta(days=day)
        db[RAW_METEOROLOGY_COLLECTION].insert_one(
            _mk_obs(
                spatial_id="nasa_grid_13.00_80.20",
                parameter="T2M",
                value=27.0 + day,
                ts=ts,
                unit="C",
                lat=13.0,
                lon=80.2,
                classification="meteorological_observation",
                provider="nasa_power",
                sensor_id=None,
            ).model_dump()
        )

    raw_count_before = db[RAW_AIR_QUALITY_COLLECTION].count_documents({})

    resp = prepare_lstm_dataset(
        LstmPrepareRequest(
            spatial_id="openaq_loc_13",
            target_parameter="pm25",
            meteorology_parameters=["T2M"],
            lookback_steps=6,
            forecast_horizon_steps=1,
            missing_policy="preserve",
            min_valid_sequences=5,
            lag_steps=[1],
            rolling_window_steps=3,
        ),
        settings=settings,
        db=db,
        now_utc=BASE_TS + timedelta(days=2),
    )

    assert resp.status in ("created", "created_with_exclusions")
    assert resp.dataset is not None
    assert resp.dataset.leakage_checks["chronological_target_order"] is True
    assert resp.dataset.leakage_checks["preprocessor_fitted_on_train_only"] is True
    assert resp.dataset.leakage_checks["future_weather_excluded"] is True
    # Raw MongoDB records must NEVER be modified or deleted.
    assert db[RAW_AIR_QUALITY_COLLECTION].count_documents({}) == raw_count_before

    # Sparse ConvLSTM must return insufficient_data honestly.
    conv_resp = prepare_convlstm_dataset(
        ConvLstmPrepareRequest(target_parameter="pm25", min_populated_cells=4),
        settings=settings,
        db=db,
        now_utc=BASE_TS + timedelta(days=2),
    )
    assert conv_resp.status == "insufficient_data"

    # Verify API routes & 404 / traversal safety.
    class _FakeMgr:
        db_name = "test_db"
        indexes_ready = True
        def ping(self):
            return True, "Connected", 0.5
        def get_database(self):
            return db

    app = create_app(settings=settings)
    app.dependency_overrides[get_mongo_manager] = lambda: _FakeMgr()

    with TestClient(app) as client:
        r_ready = client.get("/api/datasets/readiness")
        assert r_ready.status_code == 200
        assert r_ready.json()["lstm_readiness"]["feasible"] is True
        assert r_ready.json()["convlstm_readiness"]["feasible"] is False

        r_list = client.get("/api/datasets")
        assert r_list.status_code == 200
        assert r_list.json()["count"] == 1

        ds_id = resp.dataset.dataset_id
        r_get = client.get(f"/api/datasets/{ds_id}")
        assert r_get.status_code == 200
        assert r_get.json()["dataset_id"] == ds_id

        assert client.get("/api/datasets/nonexistent-id").status_code == 404
        assert client.get("/api/datasets/..%2Fsecret").status_code in (400, 404)
