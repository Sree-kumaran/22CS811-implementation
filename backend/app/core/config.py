"""Application configuration loaded from environment variables."""

from functools import lru_cache
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

AppEnv = Literal["development", "test", "staging", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE_PATH = BACKEND_DIR / ".env"
_PLACEHOLDER_PREFIXES = ("replace_with_", "your_", "<replace")


class ConfigurationError(RuntimeError):
    """Raised when required application configuration is invalid."""


class Settings(BaseSettings):
    """Typed runtime settings sourced from environment variables and backend/.env."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE_PATH,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application metadata
    app_name: str = Field(
        default="Real-Time Air Quality Forecasting and Pollution Hotspot Prediction",
        min_length=1,
    )
    app_env: AppEnv = "development"
    app_version: str = Field(default="0.1.0", min_length=1)
    log_level: LogLevel = "INFO"

    # API server
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    # Database (MongoDB)
    mongodb_uri: str = Field(default="mongodb://localhost:27017", min_length=1)
    mongodb_db_name: str = Field(default="air_quality_forecasting", min_length=1)
    mongodb_server_selection_timeout_ms: int = Field(default=3000, ge=500, le=30000)

    # Data pipeline, sliding window & retention settings
    raw_data_retention_hours: int = Field(default=72, ge=1, le=8760)
    data_freshness_hours: int = Field(default=24, ge=1, le=720)
    meteorology_freshness_hours: int = Field(default=168, ge=1, le=2160)
    aggregate_retention_days: int = Field(default=90, ge=1, le=3650)
    aggregation_interval_minutes: int = Field(default=60, ge=5, le=1440)
    max_ingestion_batch_size: int = Field(default=200, ge=1, le=2000)
    future_timestamp_skew_minutes: int = Field(default=10, ge=0, le=1440)

    # OpenAQ API v3
    openaq_api_key: SecretStr | None = None
    openaq_base_url: str = Field(default="https://api.openaq.org/v3", min_length=1)

    # NASA POWER API (no API key required)
    nasa_power_base_url: str = Field(
        default="https://power.larc.nasa.gov/api/temporal/daily/regional",
        min_length=1,
    )

    # Shared external HTTP timeout settings (seconds)
    external_connect_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    external_read_timeout_seconds: float = Field(default=20.0, gt=0, le=120)

    # Derived dataset artifact storage (local versioned directory; never stores secrets)
    dataset_artifacts_dir: str = Field(default="data/datasets", min_length=1)

    # Deferred provider placeholders
    openweather_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    groq_model: str = "llama-3.1-8b-instant"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if not isinstance(parsed, list):
                    raise ValueError("CORS_ORIGINS JSON value must be a list of origins.")
                return [str(item).strip() for item in parsed if str(item).strip()]
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        raise ValueError("CORS_ORIGINS must be a comma-separated string or JSON list.")

    @field_validator("mongodb_uri")
    @classmethod
    def validate_mongodb_uri(cls, value: str) -> str:
        if not value.startswith(("mongodb://", "mongodb+srv://")):
            raise ValueError(
                "MONGODB_URI must start with 'mongodb://' or 'mongodb+srv://'."
            )
        return value

    @field_validator("openaq_base_url", "nasa_power_base_url")
    @classmethod
    def validate_http_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("Provider base URL must start with 'http://' or 'https://'.")
        return cleaned

    @field_validator("openaq_api_key", "openweather_api_key", "groq_api_key", mode="before")
    @classmethod
    def normalize_blank_or_placeholder_secret(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return None
            if stripped.lower().startswith(_PLACEHOLDER_PREFIXES):
                return None
        return value

    @property
    def is_openaq_configured(self) -> bool:
        return self.openaq_api_key is not None

    @property
    def is_openweather_configured(self) -> bool:
        return self.openweather_api_key is not None

    @property
    def is_groq_configured(self) -> bool:
        return self.groq_api_key is not None


def _format_validation_error(exc: ValidationError) -> str:
    details = []
    for err in exc.errors():
        field = ".".join(str(part) for part in err.get("loc", ())) or "unknown"
        msg = err.get("msg", "Invalid value")
        details.append(f"  - {field}: {msg}")
    return (
        "Invalid backend configuration. Check environment variables or backend/.env:\n"
        + "\n".join(details)
    )


def load_settings(**overrides: object) -> Settings:
    """Load and validate settings, raising an actionable ConfigurationError on failure."""
    try:
        return Settings(**overrides)
    except ValidationError as exc:
        raise ConfigurationError(_format_validation_error(exc)) from exc


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings for the running process."""
    return load_settings()
