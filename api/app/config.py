"""API settings."""
from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://microclimate:change_me_local_only@localhost:5432/microclimate"
    )

    # Redis
    redis_url: str = Field(default="redis://localhost:6379/0")

    # CORS — comma-separated list, parsed in main.py
    api_cors_origins: str = "http://localhost:3000"

    # OneMap
    onemap_email: str | None = None
    onemap_password: str | None = None
    onemap_token: str | None = None

    # Models
    nowcaster_model_path: str = "models/nowcaster.onnx"
    nowcaster_backend: str = "optical_flow"  # 'optical_flow' | 'onnx'


settings = Settings()
