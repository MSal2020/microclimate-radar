"""Forecast endpoints.

Two flavours:
  - /api/forecast/area     → NEA's official 2-hour text forecast per area
  - /api/forecast/grid     → our own gridded nowcast (rainfall mm/h, lead 0..120min)

The grid endpoint returns a base64-encoded uint8 PNG plus metadata
so the frontend can decode and animate frames cheaply.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session

router = APIRouter(prefix="/api/forecast", tags=["forecast"])


@router.get("/area")
async def area_forecast(session: AsyncSession = Depends(get_session)) -> list[dict[str, Any]]:
    """Latest NEA 2-hour area forecast per area."""
    sql = text(
        """
        SELECT DISTINCT ON (area_name)
               area_name,
               valid_from,
               valid_to,
               ST_Y(area_location::geometry) AS lat,
               ST_X(area_location::geometry) AS lon,
               forecast,
               ts
          FROM area_forecasts
         WHERE ts > now() - INTERVAL '6 hours'
        ORDER BY area_name, ts DESC;
        """
    )
    rows = (await session.execute(sql)).mappings().all()
    return [
        {
            "area": r["area_name"],
            "lat": float(r["lat"]),
            "lon": float(r["lon"]),
            "forecast": r["forecast"],
            "valid_from": r["valid_from"].isoformat() if r["valid_from"] else None,
            "valid_to": r["valid_to"].isoformat() if r["valid_to"] else None,
            "issued_at": r["ts"].isoformat() if r["ts"] else None,
        }
        for r in rows
    ]


@router.get("/grid")
async def grid_forecast(
    kind: str = Query("forecast", pattern="^(observed|forecast)$"),
    model: str | None = Query(None),
    history_minutes: int = Query(60, ge=5, le=180,
        description="Only used when kind=observed: how far back to fetch."),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Grid frames suitable for animation.

    - `kind=forecast`: one issuance, all lead-times (10..120 min in 10-min steps).
    - `kind=observed`: a series of past frames at lead_min=0, one per 5-min bucket
      within the last `history_minutes`.
    """
    if kind == "forecast":
        sql = text(
            """
            SELECT ts, kind, lead_min, width, height,
                   ST_AsGeoJSON(bbox) AS bbox_geojson,
                   scale, data, model
              FROM rain_grid_frames
             WHERE kind = 'forecast'
               AND (CAST(:model AS TEXT) IS NULL OR model = :model)
               AND ts = (
                 SELECT MAX(ts) FROM rain_grid_frames
                  WHERE kind = 'forecast'
                    AND (CAST(:model AS TEXT) IS NULL OR model = :model)
               )
             ORDER BY lead_min;
            """
        )
        params: dict[str, Any] = {"model": model}
    else:
        sql = text(
            """
            SELECT ts, kind, lead_min, width, height,
                   ST_AsGeoJSON(bbox) AS bbox_geojson,
                   scale, data, model
              FROM rain_grid_frames
             WHERE kind = 'observed'
               AND (CAST(:model AS TEXT) IS NULL OR model = :model)
               AND ts >= now() - make_interval(mins => :hist)
             ORDER BY ts;
            """
        )
        params = {"model": model, "hist": history_minutes}

    rows = (await session.execute(sql, params)).mappings().all()
    if not rows:
        return {"frames": [], "as_of": datetime.now(timezone.utc).isoformat()}

    return {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "kind": kind,
        "model": rows[0]["model"],
        "frames": [
            {
                "ts": r["ts"].isoformat(),
                "lead_min": r["lead_min"],
                "width": r["width"],
                "height": r["height"],
                "bbox": r["bbox_geojson"],
                "scale_mm_per_unit": float(r["scale"]),
                "data_b64": base64.b64encode(r["data"]).decode("ascii"),
            }
            for r in rows
        ],
    }
