"""Worker entrypoint.

Schedules a small set of jobs:
  - scalar polls (rainfall/temp/humidity/wind*) every INGEST_POLL_SECONDS
  - lightning every 60 s
  - 2-h area forecast every 5 min (NEA refreshes every ~30 min;
    we poll often so a freshly-started worker catches up quickly)

After each successful write, publishes a small message on Redis so
the API can fan it out over WebSocket without polling the DB.
"""
from __future__ import annotations

import asyncio
import json
import signal
from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis
import structlog
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from .config import settings
from .gridder import run_once as run_gridder_once
from .logging_config import configure_logging
from .nea import NeaClient
from .writer import Writer

configure_logging()
log = structlog.get_logger(__name__)


# ----- jobs -----
async def poll_scalar(nea: NeaClient, writer: Writer, redis: aioredis.Redis, variable: str) -> None:
    try:
        stations, readings = await nea.fetch_scalar(variable)
    except Exception as e:  # noqa: BLE001
        log.error("scalar_fetch_failed", variable=variable, err=str(e))
        return

    n_stations = writer.upsert_stations(stations, variable)
    n_readings = writer.insert_readings(readings)
    log.info(
        "scalar_ok",
        variable=variable,
        stations=n_stations,
        readings=n_readings,
    )

    if n_readings:
        await redis.publish(
            "nea.readings",
            json.dumps(
                {
                    "variable": variable,
                    "count": n_readings,
                    "ts": datetime.now(timezone.utc).isoformat(),
                }
            ),
        )


async def poll_lightning(nea: NeaClient, writer: Writer, redis: aioredis.Redis) -> None:
    try:
        strikes = await nea.fetch_lightning()
    except Exception as e:  # noqa: BLE001
        log.error("lightning_fetch_failed", err=str(e))
        return
    n = writer.insert_lightning(strikes)
    log.info("lightning_ok", strikes=n)
    if n:
        await redis.publish("nea.lightning", json.dumps({"count": n}))


async def run_gridder(redis: aioredis.Redis) -> None:
    """Compute observed + forecast rain grids for the current 5-min bucket."""
    try:
        stats = await asyncio.to_thread(run_gridder_once)
    except Exception as e:  # noqa: BLE001
        log.error("gridder_failed", err=str(e))
        return
    if stats.get("observed") or stats.get("forecast"):
        await redis.publish("nea.grid", json.dumps(stats))


async def poll_forecast(nea: NeaClient, writer: Writer, redis: aioredis.Redis) -> None:
    try:
        fcs = await nea.fetch_area_forecast()
    except Exception as e:  # noqa: BLE001
        log.error("forecast_fetch_failed", err=str(e))
        return
    n = writer.upsert_area_forecasts(fcs)
    log.info("forecast_ok", areas=n)
    if n:
        await redis.publish("nea.forecast", json.dumps({"count": n}))


# ----- main -----
async def main() -> None:
    log.info(
        "ingest_starting",
        poll_seconds=settings.ingest_poll_seconds,
        nea_base=settings.nea_base_url,
    )

    nea = NeaClient(settings.nea_base_url)
    writer = Writer(settings.sync_database_url)
    redis = aioredis.from_url(settings.redis_url, decode_responses=True)

    sched = AsyncIOScheduler(timezone="UTC")

    scalar_vars = ["rainfall", "air_temperature", "relative_humidity", "wind_speed", "wind_direction"]
    jitters = {
        "rainfall": settings.rainfall_jitter,
        "air_temperature": settings.temperature_jitter,
        "relative_humidity": settings.humidity_jitter,
        "wind_speed": settings.wind_jitter,
        "wind_direction": settings.wind_jitter + 2,
    }

    for var in scalar_vars:
        sched.add_job(
            poll_scalar,
            trigger=IntervalTrigger(seconds=settings.ingest_poll_seconds, jitter=jitters[var]),
            args=(nea, writer, redis, var),
            id=f"poll_{var}",
            replace_existing=True,
            next_run_time=datetime.now(timezone.utc),
        )

    sched.add_job(
        poll_lightning,
        trigger=IntervalTrigger(seconds=60, jitter=settings.lightning_jitter),
        args=(nea, writer, redis),
        id="poll_lightning",
        replace_existing=True,
        next_run_time=datetime.now(timezone.utc),
    )

    sched.add_job(
        poll_forecast,
        trigger=IntervalTrigger(minutes=5, jitter=settings.forecast_jitter),
        args=(nea, writer, redis),
        id="poll_forecast",
        replace_existing=True,
        next_run_time=datetime.now(timezone.utc),
    )

    # Gridder runs every 5 min, ~60s after each :00/:05/:10... boundary so
    # the latest rainfall reads have time to land in the DB.
    sched.add_job(
        run_gridder,
        trigger=IntervalTrigger(minutes=5, jitter=20),
        args=(redis,),
        id="run_gridder",
        replace_existing=True,
        next_run_time=datetime.now(timezone.utc) + timedelta(seconds=20),
    )

    sched.start()
    log.info("ingest_started")

    # Wait until told to stop.
    stop_event = asyncio.Event()

    def _stop(*_: object) -> None:
        log.info("ingest_stop_signal")
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _stop)
        except NotImplementedError:
            # Windows / some containers don't support add_signal_handler
            pass

    await stop_event.wait()

    sched.shutdown(wait=False)
    await nea.aclose()
    await redis.aclose()
    log.info("ingest_stopped")


if __name__ == "__main__":
    asyncio.run(main())
