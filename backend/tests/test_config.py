"""Unit tests for application configuration loading and validation."""

import pytest

from app.core.config import ConfigurationError, load_settings


def test_default_settings_do_not_require_external_api_keys() -> None:
    settings = load_settings(_env_file=None)

    assert settings.app_env == "development"
    assert settings.mongodb_uri == "mongodb://localhost:27017"
    assert settings.mongodb_db_name == "air_quality_forecasting"
    assert settings.openaq_base_url == "https://api.openaq.org/v3"
    assert (
        settings.nasa_power_base_url
        == "https://power.larc.nasa.gov/api/temporal/daily/regional"
    )
    assert settings.is_openaq_configured is False
    assert settings.is_openweather_configured is False
    assert settings.is_groq_configured is False


def test_placeholder_secret_values_normalize_to_none() -> None:
    settings = load_settings(
        _env_file=None,
        openaq_api_key="replace_with_your_new_openaq_api_key",
        groq_api_key="YOUR_GROQ_KEY",
    )
    assert settings.openaq_api_key is None
    assert settings.is_openaq_configured is False
    assert settings.groq_api_key is None


def test_invalid_provider_url_raises_configuration_error() -> None:
    with pytest.raises(ConfigurationError) as exc_info:
        load_settings(_env_file=None, nasa_power_base_url="ftp://power.example.com")
    assert "nasa_power_base_url" in str(exc_info.value)


def test_cors_origins_parses_comma_separated_and_json_formats() -> None:
    csv_settings = load_settings(
        _env_file=None,
        cors_origins="http://localhost:5173, https://example.com ",
    )
    assert csv_settings.cors_origins == ["http://localhost:5173", "https://example.com"]

    json_settings = load_settings(
        _env_file=None,
        cors_origins='["http://localhost:3000", "http://127.0.0.1:5173"]',
    )
    assert json_settings.cors_origins == [
        "http://localhost:3000",
        "http://127.0.0.1:5173",
    ]

    empty_settings = load_settings(_env_file=None, cors_origins="   ")
    assert empty_settings.cors_origins == []


def test_blank_secret_values_normalize_to_none() -> None:
    settings = load_settings(
        _env_file=None,
        openaq_api_key="   ",
        openweather_api_key="",
        groq_api_key="  \t ",
    )
    assert settings.openaq_api_key is None
    assert settings.openweather_api_key is None
    assert settings.groq_api_key is None


def test_secret_values_are_masked_in_repr() -> None:
    fake_secret = "super-secret-value-for-test-only"
    settings = load_settings(_env_file=None, groq_api_key=fake_secret)

    assert settings.is_groq_configured is True
    assert fake_secret not in repr(settings)


def test_invalid_mongodb_uri_raises_actionable_error() -> None:
    with pytest.raises(ConfigurationError) as exc_info:
        load_settings(_env_file=None, mongodb_uri="http://localhost:27017")

    message = str(exc_info.value)
    assert "Invalid backend configuration" in message
    assert "mongodb_uri" in message
    assert "mongodb://" in message


def test_invalid_app_env_and_port_raise_configuration_error() -> None:
    with pytest.raises(ConfigurationError) as env_exc:
        load_settings(_env_file=None, app_env="invalid-env")
    assert "app_env" in str(env_exc.value)

    with pytest.raises(ConfigurationError) as port_exc:
        load_settings(_env_file=None, api_port=70000)
    assert "api_port" in str(port_exc.value)
