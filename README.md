# Real-Time Air Quality Forecasting and Pollution Hotspot Prediction

A full-stack application designed to collect live air-quality and weather observations, maintain a bounded sliding window of recent readings, forecast short-term pollution levels, rank potential pollution hotspots, and generate evidence-grounded natural-language explanations through a hosted LLM.

> **Current status:** **Increment 00 (Project Foundation and Architecture)** is complete. Only the project structure, configuration layer, FastAPI health endpoint, React/Vite application shell, documentation, and foundational tests are implemented.

## Architecture and Folder Structure

The project uses separate frontend and backend applications so each runtime, dependency set, and startup workflow stays independent. See [ADR 0001](docs/adr/0001-initial-architecture.md) for the full technology and boundary rationale.

```text
22CS811-project/
├── .gitignore
├── README.md
├── docs/
│   └── adr/
│       └── 0001-initial-architecture.md
├── backend/
│   ├── .env.example
│   ├── pyproject.toml
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   ├── app/
│   │   ├── main.py                  # FastAPI app factory, lifespan logging, CORS, routes
│   │   ├── api/
│   │   │   ├── routes/
│   │   │   │   └── health.py        # GET /api/health
│   │   │   └── schemas/
│   │   │       └── health.py        # HealthResponse Pydantic schema
│   │   ├── core/
│   │   │   ├── config.py            # Typed env-var settings (pydantic-settings)
│   │   │   └── logging.py           # Centralized logging setup
│   │   └── services/
│   │       └── health_service.py    # Builds structured health response
│   └── tests/
│       ├── conftest.py
│       ├── test_config.py
│       └── test_health.py
└── frontend/
    ├── .env.example
    ├── index.html
    ├── package.json
    ├── vite.config.js
    └── src/
        ├── main.jsx
        ├── App.jsx
        ├── index.css
        ├── api/
        │   ├── client.js            # Fetch wrapper using VITE_API_BASE_URL
        │   └── health.js            # GET /api/health helper
        └── components/
            ├── AppLayout.jsx        # Header, main container, footer shell
            └── StatusCard.jsx       # Live backend health indicator
```

### Planned Future Module Boundaries

These packages/folders will be added only as their increments are implemented (no empty boilerplate is created upfront):

- **Backend (`backend/app/`):** `providers/` (OpenAQ, OpenWeather, Groq), `normalization/`, `windowing/`, `repositories/` (MongoDB), `forecasting/` (scikit-learn, XGBoost), `hotspots/`, `explainability/` (SHAP + LLM).
- **Frontend (`frontend/src/`):** `pages/`, `visualizations/` (Leaflet maps & charts), `states/` (loading, error, empty, stale-data views).

## Prerequisites

- **Python 3.12** (recommended; has mature Windows wheel support for `pandas`, `numpy`, `scikit-learn`, `xgboost`, and `shap`)
- **Node.js** (v18+ recommended; verified with v24.12.0) and **npm**
- **Git**
- **MongoDB** (local service or Atlas URI — *not* required to start the backend health check or frontend shell in Increment 00)

## Installation

### 1. Backend setup

Open PowerShell in the project root:

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

*(On macOS/Linux: `python3.12 -m venv .venv && source .venv/bin/activate`)*

Create your local environment file from the template (optional for Increment 00 defaults):

```powershell
Copy-Item .env.example .env
```

### 2. Frontend setup

Open a second PowerShell terminal in the project root:

```powershell
cd frontend
npm install
Copy-Item .env.example .env
```

## Environment Variables

### Backend (`backend/.env`)

All backend settings are loaded from environment variables (and optionally `backend/.env`, which is git-ignored). Never commit real API keys or secrets.

| Variable | Default | Required in Inc 00 | Purpose |
| --- | --- | --- | --- |
| `APP_NAME` | `Real-Time Air Quality Forecasting and Pollution Hotspot Prediction` | No | Application display name |
| `APP_ENV` | `development` | No | Runtime environment (`development`, `test`, `staging`, `production`) |
| `APP_VERSION` | `0.1.0` | No | Semantic API version |
| `LOG_LEVEL` | `INFO` | No | Logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`) |
| `API_HOST` | `127.0.0.1` | No | Bind host for Uvicorn |
| `API_PORT` | `8000` | No | Bind port for Uvicorn (`1`–`65535`) |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | No | Allowed frontend origins (comma-separated or JSON array) |
| `MONGODB_URI` | `mongodb://localhost:27017` | No | MongoDB connection URI (`mongodb://` or `mongodb+srv://`) |
| `MONGODB_DB_NAME` | `air_quality_forecasting` | No | Target MongoDB database name |
| `OPENAQ_API_KEY` | *(blank)* | No | Placeholder for future OpenAQ integration |
| `OPENWEATHER_API_KEY` | *(blank)* | No | Placeholder for future OpenWeather integration |
| `GROQ_API_KEY` | *(blank)* | No | Placeholder for future Groq LLM integration |
| `GROQ_MODEL` | `llama-3.1-8b-instant` | No | Default model name for future Groq integration |

### Frontend (`frontend/.env`)

Only public `VITE_`-prefixed configuration is allowed in the frontend. Never put private backend credentials or external API keys here.

| Variable | Default | Required in Inc 00 | Purpose |
| --- | --- | --- | --- |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | No | Base URL for backend API requests |

## Running the Applications

Run the backend and frontend independently in separate terminals.

### Start Backend

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- Health endpoint: `http://127.0.0.1:8000/api/health`
- Interactive OpenAPI docs: `http://127.0.0.1:8000/docs`

### Start Frontend

```powershell
cd frontend
npm run dev
```

- Application shell: `http://127.0.0.1:5173`

### Production Frontend Build

```powershell
cd frontend
npm run build
```

## Running Tests

### Backend tests

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m pytest
```

## Implemented in Increment 00

- Separate `backend/` (FastAPI) and `frontend/` (React + Vite, JS/JSX) project layout.
- Typed backend configuration via `pydantic-settings` with startup validation, `SecretStr` masking, and actionable `ConfigurationError` messages.
- Centralized backend logging and CORS configuration.
- `GET /api/health` returning structured JSON (`status`, `service`, `version`, `environment`, UTC `timestamp`, `database` state, and `external_providers` configuration state without exposing secrets).
- Minimal React application shell showing the full project name, live backend health check (`loading` / `ready` / `error` states), and no fake environmental data.
- Environment variable templates (`backend/.env.example`, `frontend/.env.example`) and root `.gitignore`.
- Automated `pytest` suite covering configuration validation and `GET /api/health`.
- Architecture Decision Record (`docs/adr/0001-initial-architecture.md`).

## Intentionally Deferred to Later Increments

- MongoDB connection management, repositories, and database connectivity health checks.
- OpenAQ and OpenWeather API adapters and background ingestion worker.
- Data validation, schema normalization, and bounded sliding-window management/aggregation.
- Short-term pollution forecasting models (`scikit-learn`, `XGBoost`) and model evaluation.
- Pollution hotspot scoring, ranking, and geospatial visualization (`Leaflet`).
- Feature attribution (`SHAP`) and evidence-grounded explanations via the Groq LLM API.
- Full dashboard views, charts, stale-data/empty-state components, and alerting.
