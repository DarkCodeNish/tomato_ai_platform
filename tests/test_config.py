"""Tests for Pydantic configuration loading."""

from shared.config import Settings, get_settings


def test_settings_defaults() -> None:
    settings = Settings()
    assert settings.app_env == "development"
    assert settings.trace_stream_key == "tomato:traces"
    assert settings.trace_consumer_group == "trace-workers"


def test_get_settings_cached() -> None:
    s1 = get_settings()
    s2 = get_settings()
    assert s1 is s2
