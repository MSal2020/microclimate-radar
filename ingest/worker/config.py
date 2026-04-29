"""Centralised settings for the ingestion worker.

Reads the same `.env` the rest of the stack uses; defaults are
chosen so the worker still runs (against a local Postgres) even
if a few values are missing.
"""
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

    # ---------- Database ----------
    sync_database_url: str = Field(
        default="postgresql://microclimate:change_me_local_only@localhost:5432/microclimate"
    )

    # ---------- Redis (used to publish "new readings" events to the API) ----------
    redis_url: str = Field(default="redis://localhost:6379/0")

    # ---------- NEA / data.gov.sg ----------
    nea_base_url: str = Field(default="https://api.data.gov.sg/v1/environment")

    # ---------- OneMap ----------
    onemap_email: str | None = None
    onemap_password: str | None = None
    onemap_token: str | None = None

    # ---------- Polling ----------
    ingest_poll_seconds: int = 60
    ingest_backfill_on_start: bool = True

    # Stagger windows (seconds) so we don't slam NEA all at once.
    rainfall_jitter: int = 0
    temperature_jitter: int = 5
    humidity_jitter: int = 10
    wind_jitter: int = 15
    forecast_jitter: int = 20
    lightning_jitter: int = 25


settings = Settings()
