"""Application configuration using Pydantic Settings."""

from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized typed configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development")
    log_level: str = Field(default="INFO")
    service_name: str = Field(default="tomato-ai-platform")

    database_url: str = Field(
        default="postgresql+asyncpg://tomato:tomato_dev_password@postgres:5432/tomato_ai"
    )
    redis_url: str = Field(default="redis://redis:6379/0")

    trace_stream_key: str = Field(default="tomato:traces")
    trace_consumer_group: str = Field(default="trace-workers")

    openai_api_key: str = Field(default="")
    openai_default_model: str = Field(default="gpt-4o-mini")
    gemini_api_key: str = Field(default="")
    gemini_default_model: str = Field(default="gemini-2.5-flash")

    enable_eval_hooks: bool = Field(default=False)
    usd_to_inr_rate: float = Field(default=84.0)

    semantic_cache_enabled: bool = Field(default=True)
    semantic_cache_similarity_threshold: float = Field(default=0.95, ge=0.0, le=1.0)
    semantic_cache_ttl_seconds: int = Field(default=3600, gt=0)


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
