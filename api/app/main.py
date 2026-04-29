"""FastAPI app entrypoint."""
from __future__ import annotations

from contextlib import asynccontextmanager

import redis.asyncio as aioredis
import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .onemap import OneMapClient
from .routers import forecast, now, onemap, parks, stations, ws

log = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Redis (shared by OneMap client and the WS hub)
    redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    app.state.redis = redis

    # OneMap helper
    app.state.onemap = OneMapClient(redis)

    # WS fan-out hub
    app.state.ws_hub = ws.Hub(settings.redis_url)
    await app.state.ws_hub.start()

    log.info("api_started")
    try:
        yield
    finally:
        await app.state.ws_hub.stop()
        await app.state.onemap.aclose()
        await redis.aclose()
        log.info("api_stopped")


app = FastAPI(
    title="Microclimate Radar API",
    version="0.1.0",
    lifespan=lifespan,
)

origins = [o.strip() for o in settings.api_cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(stations.router)
app.include_router(now.router)
app.include_router(forecast.router)
app.include_router(parks.router)
app.include_router(onemap.router)
app.include_router(ws.router)
