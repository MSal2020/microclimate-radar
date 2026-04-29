"""Endpoints around current/recent observed conditions."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session

router = APIRouter(prefix="/api/now", tags=["now"])


@router.get("")
async def now_summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Single-shot summary used by the top bar of the UI."""
    sql = text(
        """
        WITH latest AS (
          SELECT DISTINCT ON (variable, station_id)
                 variable, station_id, ts, value
            FROM station_readings
           WHERE ts > now() - INTERVAL '15 minutes'
        ORDER BY variable, station_id, ts DESC
        )
        SELECT variable,
               COUNT(*)         AS stations,
               ROUND(AVG(value)::numeric, 2) AS avg,
               ROUND(MIN(value)::numeric, 2) AS min,
               ROUND(MAX(value)::numeric, 2) AS max,
               MAX(ts)          AS latest_ts
          FROM latest
        GROUP BY variable;
        """
    )
    rows = (await session.execute(sql)).mappings().all()
    out: dict[str, Any] = {"as_of": datetime.now(timezone.utc).isoformat(), "variables": {}}
    for r in rows:
        out["variables"][r["variable"]] = {
            "stations": r["stations"],
            "avg": float(r["avg"]) if r["avg"] is not None else None,
            "min": float(r["min"]) if r["min"] is not None else None,
            "max": float(r["max"]) if r["max"] is not None else None,
            "latest_ts": r["latest_ts"].isoformat() if r["latest_ts"] else None,
        }
    return out


@router.get("/history")
async def history(
    variable: str = Query(..., description="rainfall | air_temperature | ..."),
    minutes: int = Query(60, ge=5, le=24 * 60),
    bucket_minutes: int = Query(5, ge=1, le=60),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    """Time-bucketed history per station."""
    sql = text(
        """
        SELECT  time_bucket(:bucket, ts) AS bucket,
                station_id,
                AVG(value) AS value
          FROM station_readings
         WHERE variable = :variable
           AND ts >= :since
        GROUP BY bucket, station_id
        ORDER BY bucket;
        """
    )
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    rows = (
        await session.execute(
            sql,
            {
                "variable": variable,
                "since": since,
                "bucket": f"{bucket_minutes} minutes",
            },
        )
    ).mappings().all()
    return [
        {
            "ts": r["bucket"].isoformat(),
            "station_id": r["station_id"],
            "value": float(r["value"]),
        }
        for r in rows
    ]


@router.get("/lightning")
async def lightning(
    minutes: int = Query(30, ge=1, le=180),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    sql = text(
        """
        SELECT ts,
               ST_Y(location::geometry) AS lat,
               ST_X(location::geometry) AS lon,
               type,
               description
          FROM lightning_strikes
         WHERE ts >= :since
        ORDER BY ts DESC
         LIMIT 1000;
        """
    )
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    rows = (await session.execute(sql, {"since": since})).mappings().all()
    return [
        {
            "ts": r["ts"].isoformat(),
            "lat": float(r["lat"]),
            "lon": float(r["lon"]),
            "type": r["type"],
            "description": r["description"],
        }
        for r in rows
    ]
