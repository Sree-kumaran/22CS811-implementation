# Real-Time Air Quality Forecasting and Pollution Hotspot Prediction Using Data Science

A full-stack application designed to collect live air-quality and weather observations, maintain a bounded sliding window of recent readings in MongoDB, prepare leakage-free LSTM and ConvLSTM datasets, and later support forecasting, hotspot prediction, and evidence-grounded explanations.

> **Current status:** Increments **00** (Foundation), **01** (UI & Design System + Light/Dark Mode), **02** (OpenAQ v3 + NASA POWER Integration), **03** (Validation, MongoDB Persistence, Decaying Sliding Window & Aggregation), **04** (End-to-End Ingestion Reliability), and **05** (Time-Series Dataset Preparation & Feature Engineering) are implemented. Model training/inference, hotspot scoring, Leaflet mapping, scheduled polling, alerts, and LLM explanations are intentionally deferred.

## Architecture and Data Pipeline

The project uses separate `backend/` (FastAPI) and `frontend/` (React + Vite, JS/JSX) applications. See [ADR 0001](docs/adr/0001-initial-architecture.md) for foundational decisions.

```text
Provider response (OpenAQ v3 / NASA POWER)
  -> Schema validation & UTC normalization (-999 sentinel excluded)
  -> SHA-256 deduplication & conflict preservation
  -> MongoDB persistence (separate collections, unique + compound + TTL indexes)
  -> Application-enforced decaying sliding window & idempotent aggregation
  -> Read-only Dataset Preparation (Increment 05):
       • MongoDB readiness audit (LSTM & ConvLSTM feasibility)
       • Temporal alignment & leakage-safe daily weather lag (d - 1)
       • Spatial nearest-grid matching (haversine, max distance) / EPSG:4326 grid
       • Feature engineering (cyclical calendar, lags, gap-respecting rolling stats)
       • Sequence builders (LSTM [N, L, F] / ConvLSTM [N, T, H, W, C] + NaN masks)
       • Chronological target-ordered train/val/test split
       • Training-only median imputation & z-score standardization
       • Versioned local artifacts (metadata.json + dataset.npz)
```

### Source Data Assumptions & Distinctions

- **OpenAQ API v3 (`station_observation`):** Timestamped ground-station pollutant readings with sensor IDs, units, and coordinates (`raw_air_quality_observations`). Requires `OPENAQ_API_KEY` in `backend/.env`.
- **NASA POWER (`meteorological_observation`):** Gridded/regional daily meteorological data (`raw_meteorological_observations`). Requires **no API key**; the regional daily endpoint accepts **1 parameter per HTTP submission**, handled automatically by `NasaPowerClient`. Sentinel `-999` values are never stored as measurements.

## Dataset Preparation Policies (Increment 05)

### Temporal Alignment
- All timestamps normalized to timezone-aware UTC, deduplicated by `dedup_key`, sorted chronologically, and resampled onto a fixed configurable UTC interval (`sampling_interval_minutes`).
- Incompatible units for the same parameter raise an explicit error rather than being combined.
- **Future-weather leakage guard:** By default (`allow_future_weather_features=false`), station timestamps on UTC date `d` receive only the **previous completed day (`d - 1`)** NASA POWER daily value.

### Spatial Matching & Grid Preparation
- Station-level LSTM joins select the nearest NASA POWER grid point via haversine distance within `max_weather_distance_km` (default `75 km`); stations farther away receive missing weather features rather than an unrelated grid cell.
- ConvLSTM uses a deterministic regular `EPSG:4326` grid (`SpatialGridSpec`, max `64×64`), recording cell occupancy, duplicate assignments, and boolean validity masks. **Unobserved cells remain `NaN` — never zero-filled.**

### Feature Engineering & Missing-Data Policy
- Uses only parameters actually stored in MongoDB.
- Cyclical `sin`/`cos` encodings for hour, day-of-week, and month derived in `calendar_timezone` (underlying timestamps stay UTC).
- Strictly historical lag features (`shift(k)`) and gap-respecting rolling `mean`/`std` (`min_periods=rolling_window_steps`, so windows spanning any missing timestamp produce `NaN`).
- Missing policies: `drop_incomplete`, `preserve` (imputed strictly from training medians), or `bounded_linear` (interior feature gaps only up to `max_interpolation_gap_steps`; **target values are never interpolated**).

### Sequence Construction, Splitting & Leakage Prevention
- **LSTM:** `X[i]` covers `[t-L+1 .. t]`; `y[i]` is `t+H` (`single_step`) or `[t+1 .. t+H]` (`multi_step`).
- **ConvLSTM:** `X[i]` is `[T, H, W, C]`, `y[i]` is `[H, W]` concentration field, paired with boolean `input_mask`, `target_mask`, and `static_valid_mask`.
- **Splitting:** Strictly chronological by target timestamp (`train_ratio`, `val_ratio`, remainder `test`). No validation or test targets enter training labels.
- **Scaling:** `TrainingOnlyPreprocessor` fits per-feature medians, means, and stds **exclusively on `X_train`**, then transforms validation and test unchanged.

### Dataset Artifact Storage & Retention Note
- Derived datasets are saved locally under `DATASET_ARTIFACTS_DIR` (default `backend/data/datasets/<dataset_id>/`, git-ignored) as `metadata.json` + compressed `dataset.npz`. Raw MongoDB collections are never modified or deleted.
- Dataset IDs are deterministic from `(kind, spatial/target, version_tag, config_hash)` for reproducible generation.
- **Retention note:** Current raw observation retention is `72` hours (`AGGREGATE_RETENTION_DAYS=90`). Multi-week LSTM/ConvLSTM training requires a separately approved historical archive or retention strategy; Increment 05 does **not** alter retention settings.

## Environment Variables

Templates live in `backend/.env.example` and `frontend/.env.example`. Never commit `backend/.env` or real API keys.

Key backend variables:
- `MONGODB_URI` (`mongodb://localhost:27017`), `MONGODB_DB_NAME` (`air_quality_forecasting`), `MONGODB_SERVER_SELECTION_TIMEOUT_MS` (`3000`)
- `RAW_DATA_RETENTION_HOURS` (`72`), `DATA_FRESHNESS_HOURS` (`24`), `METEOROLOGY_FRESHNESS_HOURS` (`168`), `AGGREGATE_RETENTION_DAYS` (`90`), `AGGREGATION_INTERVAL_MINUTES` (`60`), `MAX_INGESTION_BATCH_SIZE` (`200`), `FUTURE_TIMESTAMP_SKEW_MINUTES` (`10`)
- `OPENAQ_API_KEY`, `OPENAQ_BASE_URL` (`https://api.openaq.org/v3`)
- `NASA_POWER_BASE_URL` (`https://power.larc.nasa.gov/api/temporal/daily/regional`)
- `DATASET_ARTIFACTS_DIR` (`data/datasets`)

## Running & Testing

```powershell
# Backend (python -m avoids Windows Application Control blocks on .exe shims)
cd backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
python -m pytest -v

# Frontend
cd frontend
npm run dev
npm test
npm run build
```

## Dataset Preparation API Endpoints

```powershell
# Read-only MongoDB data-readiness audit
Invoke-RestMethod "http://127.0.0.1:8000/api/datasets/readiness" | ConvertTo-Json -Depth 5

# List versioned derived datasets
Invoke-RestMethod "http://127.0.0.1:8000/api/datasets" | ConvertTo-Json -Depth 5

# Prepare an LSTM dataset (returns insufficient_data honestly when history is too short)
$lstm = @{
  spatial_id = "openaq_loc_13"
  target_parameter = "pm25"
  lookback_steps = 12
  forecast_horizon_steps = 1
  missing_policy = "drop_incomplete"
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/datasets/prepare/lstm" -ContentType "application/json" -Body $lstm | ConvertTo-Json -Depth 5

# Prepare a ConvLSTM grid dataset
$conv = @{
  target_parameter = "pm25"
  grid_resolution_deg = 0.5
  lookback_frames = 6
  forecast_horizon_frames = 1
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/datasets/prepare/convlstm" -ContentType "application/json" -Body $conv | ConvertTo-Json -Depth 5

# Inspect metadata manifest for one dataset version
Invoke-RestMethod "http://127.0.0.1:8000/api/datasets/<dataset_id>" | ConvertTo-Json -Depth 5
```

## Current Data-Readiness Status

As of the latest read-only audit of local MongoDB (`air_quality_forecasting`), all four collections exist with `0` documents. Both **LSTM** and **ConvLSTM** dataset preparation therefore honestly report `insufficient_data` until real observations spanning multiple stations and days are ingested.

## Intentionally Deferred

- LSTM and ConvLSTM model training, checkpoints, inference, and prediction APIs.
- Pollution hotspot scoring/ranking and Leaflet map visualization.
- Scheduled/automated polling, LLM explanations (Groq), alerts, authentication, and deployment.
