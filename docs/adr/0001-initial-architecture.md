# ADR 0001: Initial Architecture and Technology Choices

- **Status:** Accepted
- **Date:** 2026-12-19
- **Increment:** 00 (Project Foundation and Architecture)

## Context

We are building a **Real-Time Air Quality Forecasting and Pollution Hotspot Prediction** application. Over subsequent increments, the system will ingest live air-quality and weather observations, maintain a bounded sliding window of recent readings, produce short-term pollution forecasts, rank potential pollution hotspots, and generate evidence-grounded natural-language explanations via a hosted LLM.

The workspace started empty with no existing code or Git history. This ADR records the foundational technology and module-boundary decisions made before implementing domain logic.

## Decisions

### 1. Repository Structure: Separate Frontend and Backend Apps

The repository contains two independent top-level applications:

- `backend/` — Python + FastAPI service exposing REST endpoints under `/api`.
- `frontend/` — React + Vite single-page application communicating with the backend over HTTP/JSON.
- `docs/adr/` — Lightweight Architecture Decision Records.

This keeps dependencies, runtime configuration, testing, and startup workflows cleanly separated without introducing Docker, monorepo build orchestrators, or unnecessary infrastructure.

### 2. Backend Runtime: Python 3.12 Virtual Environment

The host has Python 3.14 (default), Python 3.12, and Python 3.11 installed. We pin the local virtual environment to **Python 3.12** (`py -3.12 -m venv backend/.venv`).

**Rationale:** Later increments require `pandas`, `numpy`, `scikit-learn`, `xgboost`, and `shap`. Python 3.12 has mature, prebuilt Windows wheels across the scientific and ML ecosystem, whereas newly released Python 3.14 frequently lags in C/C++-extension wheel availability.

### 2a. Frontend Bundler: `@rollup/wasm-node` Override

On this Windows host, Application Control blocked the native `@rollup/rollup-win32-x64-msvc` `.node` binary (`ERR_DLOPEN_FAILED`). `frontend/package.json` uses npm `overrides` to substitute Rollup's official WebAssembly build (`@rollup/wasm-node@4.71.1`), keeping Vite 6 builds reproducible without weakening host security policies.

### 3. Technology Stack

| Layer | Choice | Notes |
| --- | --- | --- |
| Frontend | React, Vite, JavaScript/JSX | No TypeScript to keep the stack aligned with project requirements and lightweight. |
| Backend | FastAPI + Uvicorn | Async-ready, automatic OpenAPI docs, Pydantic validation. |
| Configuration | `pydantic-settings` | Typed env-var loading with startup validation and actionable errors. |
| Database | MongoDB (`pymongo`) | Driver included for future persistence; not required to be online in Increment 00. |
| Data processing | `pandas`, `numpy` | Installed now for foundational readiness; processing logic deferred. |
| Testing | `pytest` + `httpx` | FastAPI `TestClient` tests for configuration and `/api/health`. |
| Future ML / XAI | `scikit-learn`, `xgboost`, `shap` | Deferred to later increments. |
| Future Maps | `leaflet` | Deferred to later increments. |
| Future External APIs | OpenAQ, OpenWeather, Groq | Deferred to later increments; env placeholders defined now. |

### 4. Planned Module Boundaries

Only the modules required for Increment 00 are created on disk. Future modules will follow these boundaries as each increment lands:

**Backend (`backend/app/`)**
- `api/routes/` & `api/schemas/` — HTTP routing, request/response validation *(created in Inc 00 for health)*.
- `core/` — Environment configuration, logging, startup lifecycle *(created in Inc 00)*.
- `services/` — Application orchestration and use cases *(created in Inc 00 for health)*.
- `providers/` — External API adapters (OpenAQ, OpenWeather, Groq) *(deferred)*.
- `normalization/` — Observation validation and schema normalization *(deferred)*.
- `windowing/` — Bounded sliding-window management and aggregation *(deferred)*.
- `repositories/` — MongoDB access layer *(deferred)*.
- `forecasting/` — Feature engineering, training, forecasting, evaluation *(deferred)*.
- `hotspots/` — Pollution hotspot scoring and ranking *(deferred)*.
- `explainability/` — SHAP attributions and LLM explanation generation *(deferred)*.

**Frontend (`frontend/src/`)**
- `components/` — Reusable UI and layout components *(created in Inc 00: `AppLayout`, `StatusCard`)*.
- `api/` — Backend HTTP client and endpoint helpers *(created in Inc 00)*.
- `pages/` — Route/dashboard views *(deferred)*.
- `visualizations/` — Leaflet maps and forecast charts *(deferred)*.
- `states/` — Dedicated empty, stale-data, error, and loading views *(deferred)*.

### 5. Configuration and Secrets Hygiene

- Backend reads settings from environment variables and an optional untracked `backend/.env` file via `pydantic-settings`.
- Frontend reads only `VITE_`-prefixed public configuration (`VITE_API_BASE_URL`). No private backend credentials or external API keys are ever exposed to the frontend bundle.
- `.env` files are git-ignored; only `.env.example` templates are committed.
- External API keys and a live MongoDB server are **not** required to boot the backend health check or load the frontend shell.

### 6. Explicit Exclusions

No TypeScript, second backend framework, Docker setup, authentication layer, background polling worker, mock forecasts, or synthetic environmental measurements are introduced.

## Consequences

- Contributors can boot and test both applications locally in minutes with zero external accounts or services.
- Adding new increments maps directly to dedicated packages without refactoring the core app factory or configuration layer.
- Because the backend health endpoint intentionally reports app-level readiness without requiring MongoDB in Increment 00, MongoDB connectivity checks should be added explicitly (as a separate readiness/dependency status field) when the persistence layer is introduced.
