"""Tests for MongoDB indexes, deduplication, conflict policy, sliding window, aggregation, and routes."""

from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.api.dependencies import (
    get_environmental_repository,
    get_mongo_manager,
    get_nasa_power_client,
    get_openaq_client,
)
from app.api.schemas.data_pipeline import IngestionRequest
from app.core.config import load_settings
from app.db.mongo import (
    AGGREGATES_COLLECTION,
    RAW_AIR_QUALITY_COLLECTION,
    RAW_METEOROLOGY_COLLECTION,
    DatabaseUnavailableError,
    ensure_indexes,
)
from app.main import create_app
from app.providers.exceptions import ProviderUpstreamError
from app.providers.nasa_power import NasaPowerResult, WeatherRegionBounds, WeatherRecord
from app.providers.openaq import OpenAQLocation, OpenAQObservation
from app.repositories.environmental_data import EnvironmentalDataRepository
from app.services.aggregation import compute_bucket_aggregates
from app.services.data_ingestion import run_controlled_ingestion
from app.services.data_validation import validate_openaq_observation
from tests.fake_mongo import FakeDatabase


class _StubOpenAQ:
    def __init__(self, location, observations, error=None):
        self._location = location
        self._observations = observations
        self._error = error

    def get_location_observations(self, _location_id: int):
        if self._error:
            raise self._error
        return self._location, self._observations


class _StubNasaPower:
    def __init__(self, result, error=None):
        self._result = result
        self._error = error

    def fetch_regional_daily(self, **_kwargs):
        if self._error:
            raise self._error
        return self._result


def _settings(**overrides):
    return load_settings(_env_file=None, app_env="test", **overrides)


def _loc():
    return OpenAQLocation(
        location_id=2178,
        name="Velachery",
        locality="Chennai",
        country_code="IN",
        country_name="India",
        timezone="Asia/Kolkata",
        latitude=12.99,
        longitude=80.22,
        provider_name="CPCB",
        first_updated=None,
        last_updated=None,
        parameters=["pm25"],
    )


def _obs(value: float, ts: datetime, sensor_id: int = 5001, unit: str = "µg/m³"):
    return OpenAQObservation(
        location_id=2178,
        sensor_id=sensor_id,
        parameter="pm25",
        display_name="PM2.5",
        value=value,
        unit=unit,
        observed_at_utc=ts.isoformat(),
        observed_at_local=None,
        latitude=12.99,
        longitude=80.22,
    )


def test_ensure_indexes_is_idempotent_and_creates_unique_and_ttl_indexes() -> None:
    db = FakeDatabase()
    ensure_indexes(db)
    ensure_indexes(db)  # second run must succeed cleanly

    aq_indexes = db[RAW_AIR_QUALITY_COLLECTION].indexes
    assert aq_indexes["uniq_aq_dedup_key"]["unique"] is True
    assert aq_indexes["ttl_aq_expires_at"]["expireAfterSeconds"] == 0

    met_indexes = db[RAW_METEOROLOGY_COLLECTION].indexes
    assert met_indexes["uniq_met_dedup_key"]["unique"] is True
    assert met_indexes["ttl_met_expires_at"]["expireAfterSeconds"] == 0

    agg_indexes = db[AGGREGATES_COLLECTION].indexes
    assert agg_indexes["uniq_aggregate_key"]["unique"] is True
    assert agg_indexes["ttl_agg_expires_at"]["expireAfterSeconds"] == 0


def test_deduplication_and_conflict_preservation() -> None:
    db = FakeDatabase()
    ensure_indexes(db)
    repo = EnvironmentalDataRepository(db)
    settings = _settings()
    now = datetime.now(timezone.utc)
    obs_ts = now - timedelta(hours=1)

    first, _ = validate_openaq_observation(_obs(40.0, obs_ts), _loc(), settings=settings, retrieved_at_utc=now)
    dup, _ = validate_openaq_observation(_obs(40.0, obs_ts), _loc(), settings=settings, retrieved_at_utc=now)
    conflict, _ = validate_openaq_observation(_obs(99.5, obs_ts), _loc(), settings=settings, retrieved_at_utc=now)

    assert repo.insert_observation(first)[0] == "inserted"
    assert repo.insert_observation(dup)[0] == "duplicate"
    outcome, conflict_info = repo.insert_observation(conflict)
    assert outcome == "conflict"
    assert conflict_info is not None
    assert conflict_info.existing_value == 40.0
    assert conflict_info.incoming_value == 99.5

    # Stored record must remain untouched at 40.0
    stored = db[RAW_AIR_QUALITY_COLLECTION].find_one({"dedup_key": first.dedup_key})
    assert stored["value"] == 40.0


def test_idempotent_aggregation_separates_units_and_computes_stats() -> None:
    settings = _settings()
    now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    o1, _ = validate_openaq_observation(_obs(10.0, now - timedelta(minutes=50), sensor_id=1, unit="µg/m³"), _loc(), settings=settings, retrieved_at_utc=now)
    o2, _ = validate_openaq_observation(_obs(20.0, now - timedelta(minutes=30), sensor_id=2, unit="µg/m³"), _loc(), settings=settings, retrieved_at_utc=now)
    o3_other_unit, _ = validate_openaq_observation(_obs(0.5, now - timedelta(minutes=20), sensor_id=3, unit="ppm"), _loc(), settings=settings, retrieved_at_utc=now)

    # Pass o1 twice to prove deduplication protects sample_count
    aggs = compute_bucket_aggregates(
        [o1, o1, o2, o3_other_unit],
        interval_minutes=60,
        aggregate_retention_days=90,
        computed_at_utc=now,
    )
    assert len(aggs) == 2
    by_unit = {a.unit: a for a in aggs}
    assert by_unit["µg/m³"].sample_count == 2
    assert by_unit["µg/m³"].mean == 15.0
    assert by_unit["µg/m³"].min_value == 10.0
    assert by_unit["µg/m³"].max_value == 20.0
    assert by_unit["µg/m³"].std_dev is not None
    assert by_unit["µg/m³"].expires_at_utc == now + timedelta(days=90)
    assert by_unit["ppm"].sample_count == 1
    assert by_unit["ppm"].std_dev is None


def test_ingestion_idempotency_and_partial_provider_failure() -> None:
    db = FakeDatabase()
    ensure_indexes(db)
    repo = EnvironmentalDataRepository(db)
    settings = _settings()
    now = datetime.now(timezone.utc)
    valid_ts = now - timedelta(hours=1)

    openaq_stub = _StubOpenAQ(
        _loc(),
        [_obs(32.5, valid_ts, sensor_id=101), _obs(float("nan"), valid_ts, sensor_id=102)],
    )
    nasa_ok = _StubNasaPower(
        NasaPowerResult(
            region_bounds=WeatherRegionBounds(lat_min=11, lat_max=14, lon_min=78, lon_max=81),
            start_date=str((now - timedelta(days=2)).date()),
            end_date=str((now - timedelta(days=2)).date()),
            community="RE",
            grid_points_count=1,
            fill_value=-999.0,
            parameters_metadata={},
            records=[
                WeatherRecord(
                    date=str((now - timedelta(days=2)).date()),
                    parameter="T2M",
                    parameter_label="Temp",
                    value=28.0,
                    is_missing=False,
                    unit="C",
                    latitude=12.0,
                    longitude=79.0,
                ),
                WeatherRecord(
                    date=str((now - timedelta(days=2)).date()),
                    parameter="T2M",
                    parameter_label="Temp",
                    value=-999.0,
                    is_missing=True,
                    unit="C",
                    latitude=13.0,
                    longitude=80.0,
                ),
            ],
            daily_summary=[],
            source_title="Test",
        )
    )

    req = IngestionRequest(
        source="both",
        location_id=2178,
        start_date=(now - timedelta(days=2)).date(),
        end_date=(now - timedelta(days=2)).date(),
        lat_min=11,
        lat_max=14,
        lon_min=78,
        lon_max=81,
        parameters=["T2M"],
    )

    run1 = run_controlled_ingestion(req, settings=settings, openaq_client=openaq_stub, nasa_client=nasa_ok, repo=repo)
    assert run1.status == "ok"
    assert run1.totals.inserted == 2
    assert run1.totals.rejected == 2  # 1 NaN + 1 -999 sentinel
    assert run1.totals.aggregates_upserted == 2

    # Second run with identical batch inserts 0 new docs, reports 2 duplicates
    run2 = run_controlled_ingestion(req, settings=settings, openaq_client=openaq_stub, nasa_client=nasa_ok, repo=repo)
    assert run2.totals.inserted == 0
    assert run2.totals.duplicate == 2

    # Partial failure when NASA POWER raises upstream error
    nasa_fail = _StubNasaPower(None, error=ProviderUpstreamError("nasa_power", "Upstream 503"))
    run3 = run_controlled_ingestion(req, settings=settings, openaq_client=openaq_stub, nasa_client=nasa_fail, repo=repo)
    assert run3.status == "partial"
    assert run3.openaq.status == "ok"
    assert run3.nasa_power.status == "provider_error"


def test_routes_enforce_window_pagination_and_db_failure_isolation() -> None:
    db = FakeDatabase()
    ensure_indexes(db)
    repo = EnvironmentalDataRepository(db)
    settings = _settings(raw_data_retention_hours=72, data_freshness_hours=24, max_ingestion_batch_size=10)
    app = create_app(settings=settings)
    now = datetime.now(timezone.utc)

    fresh, _ = validate_openaq_observation(_obs(21.0, now - timedelta(hours=2), sensor_id=1), _loc(), settings=settings, retrieved_at_utc=now)
    stale, _ = validate_openaq_observation(_obs(22.0, now - timedelta(hours=40), sensor_id=2), _loc(), settings=settings, retrieved_at_utc=now)
    expired_pending_ttl, _ = validate_openaq_observation(_obs(23.0, now - timedelta(hours=100), sensor_id=3), _loc(), settings=settings, retrieved_at_utc=now)
    repo.insert_observation(fresh)
    repo.insert_observation(stale)
    repo.insert_observation(expired_pending_ttl)

    app.dependency_overrides[get_environmental_repository] = lambda: repo
    app.dependency_overrides[get_openaq_client] = lambda: _StubOpenAQ(_loc(), [])
    app.dependency_overrides[get_nasa_power_client] = lambda: _StubNasaPower(None)

    with TestClient(app) as client:
        # Default excludes both stale and expired (even though TTL hasn't deleted them!)
        r_fresh = client.get("/api/data/recent")
        assert r_fresh.status_code == 200
        assert r_fresh.json()["total_returned"] == 1
        assert r_fresh.json()["observations"][0]["value"] == 21.0

        # include_stale includes stale inside window, still excludes expired!
        r_stale = client.get("/api/data/recent?include_stale=true&limit=10&offset=0")
        assert r_stale.status_code == 200
        assert r_stale.json()["total_returned"] == 2

        # Batch size exceeding configured limit rejected cleanly with 400
        r_bad_batch = client.post("/api/data/ingest", json={"source": "openaq", "location_id": 2178, "max_batch_size": 999})
        assert r_bad_batch.status_code == 400

    # Database unavailable check: /api/data/recent -> 503, /api/data/health -> degraded, /api/health -> still 200 ok
    class _DownMongo:
        db_name = "down_db"
        indexes_ready = False
        def ping(self):
            return False, "MongoDB offline", None
        def get_database(self):
            raise DatabaseUnavailableError("MongoDB offline")

    down_app = create_app(settings=settings)
    down_app.dependency_overrides[get_mongo_manager] = lambda: _DownMongo()
    with TestClient(down_app) as client:
        assert client.get("/api/health").status_code == 200
        dh = client.get("/api/data/health")
        assert dh.status_code == 200
        assert dh.json()["status"] == "degraded"
        assert dh.json()["database"]["connected"] is False
        assert client.get("/api/data/recent").status_code == 503


def test_multi_location_openaq_ingestion_isolates_station_failures_and_audits_runs() -> None:
    db = FakeDatabase()
    ensure_indexes(db)
    repo = EnvironmentalDataRepository(db)
    settings = _settings()
    now = datetime.now(timezone.utc)
    obs_ts = now - timedelta(hours=1)

    class _MultiOpenAQ:
        def get_location_observations(self, location_id: int):
            if location_id == 9999:
                raise ProviderUpstreamError("openaq", "Rate limited (HTTP 429)")
            loc = OpenAQLocation(
                location_id=location_id,
                name=f"Station {location_id}",
                locality="Chennai",
                country_code="IN",
                country_name="India",
                timezone="Asia/Kolkata",
                latitude=12.99,
                longitude=80.22,
                provider_name="CPCB",
                first_updated=None,
                last_updated=None,
                parameters=["pm25"],
            )
            obs = OpenAQObservation(
                location_id=location_id,
                sensor_id=location_id * 10,
                parameter="pm25",
                display_name="PM2.5",
                value=31.0,
                unit="µg/m³",
                observed_at_utc=obs_ts.isoformat(),
                observed_at_local=None,
                latitude=12.99,
                longitude=80.22,
            )
            return loc, [obs]

    req = IngestionRequest(source="openaq", location_ids=[2178, 9999, 2178])
    result = run_controlled_ingestion(
        req,
        settings=settings,
        openaq_client=_MultiOpenAQ(),
        nasa_client=_StubNasaPower(None),
        repo=repo,
    )

    assert result.status == "partial"
    assert result.openaq.status == "partial"
    assert result.openaq.location_ids_processed == [2178]
    assert "9999" in result.openaq.failed_locations
    assert result.totals.inserted == 1

    # Verify audit history persists providers, per-source status, and error details
    runs = repo.list_ingestion_runs(limit=5)
    assert len(runs) == 1
    assert runs[0].providers == ["openaq"]
    assert runs[0].per_source_status["openaq"] == "partial"
    assert "openaq" in runs[0].error_details


def test_all_rejected_payload_is_not_reported_as_ok_and_ingestion_status_route() -> None:
    db = FakeDatabase()
    ensure_indexes(db)
    repo = EnvironmentalDataRepository(db)
    settings = _settings(openaq_api_key="top-secret-test-key-never-leak")
    now = datetime.now(timezone.utc)

    # All records invalid (NaN) -> must NOT return overall status "ok"
    bad_openaq = _StubOpenAQ(_loc(), [_obs(float("nan"), now - timedelta(hours=1), sensor_id=1)])
    run = run_controlled_ingestion(
        IngestionRequest(source="openaq", location_id=2178),
        settings=settings,
        openaq_client=bad_openaq,
        nasa_client=_StubNasaPower(None),
        repo=repo,
    )
    assert run.status == "failed"
    assert run.openaq.status == "validation_error"
    assert run.totals.inserted == 0
    assert run.totals.rejected == 1

    class _FakeMongoManager:
        db_name = "test_db"
        indexes_ready = True
        def ping(self):
            return True, "Connected", 1.2
        def get_database(self):
            return db

    app = create_app(settings=settings)
    app.dependency_overrides[get_mongo_manager] = lambda: _FakeMongoManager()
    with TestClient(app) as client:
        resp = client.get("/api/data/ingestion/status?limit=5")

    assert resp.status_code == 200
    assert "top-secret-test-key-never-leak" not in resp.text
    assert resp.json()["database_connected"] is True
    assert resp.json()["last_ingestion_run"]["status"] == "failed"
    assert len(resp.json()["recent_runs"]) == 1
