"""Park scoring endpoints.

The "outdoor score" combines:
  - rainfall risk over the next 2 h, sampled from our **gridded nowcast**
    at the park's centroid (preferred), falling back to the NEA area
    forecast text when no grid has been produced yet.
  - predicted temperature (cooler = better)
  - lightning within 5 km
  - wind comfort
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..grid import (
    ForecastSeries,
    FrameMeta,
    decode_grid,
    parse_bbox_geojson,
    sample_bilinear,
)

router = APIRouter(prefix="/api/parks", tags=["parks"])


# Rough mapping of NEA forecast strings → P(rain) in next 2h.
_RAIN_PROB = {
    "fair": 0.05,
    "fair (day)": 0.05,
    "fair (night)": 0.05,
    "fair and warm": 0.05,
    "partly cloudy": 0.10,
    "partly cloudy (day)": 0.10,
    "partly cloudy (night)": 0.10,
    "cloudy": 0.20,
    "hazy": 0.05,
    "slightly hazy": 0.05,
    "windy": 0.10,
    "mist": 0.10,
    "fog": 0.10,
    "light rain": 0.55,
    "moderate rain": 0.75,
    "heavy rain": 0.90,
    "passing showers": 0.50,
    "light showers": 0.55,
    "showers": 0.70,
    "heavy showers": 0.85,
    "thundery showers": 0.85,
    "heavy thundery showers": 0.95,
    "heavy thundery showers with gusty winds": 0.98,
}


def _rain_prob_from_text(forecast: str | None) -> float:
    if not forecast:
        return 0.30
    return _RAIN_PROB.get(forecast.strip().lower(), 0.30)


# ---------- Grid-based rain score ----------


def _activity_weights(activity: str) -> dict[str, float]:
    # Higher weight = more important to that activity.
    if activity == "running":
        return {"rain": 0.45, "heat": 0.30, "lightning": 0.20, "wind": 0.05}
    if activity == "cycling":
        return {"rain": 0.35, "heat": 0.20, "lightning": 0.20, "wind": 0.25}
    if activity == "picnic":
        return {"rain": 0.55, "heat": 0.15, "lightning": 0.20, "wind": 0.10}
    if activity == "kids":
        return {"rain": 0.40, "heat": 0.25, "lightning": 0.30, "wind": 0.05}
    return {"rain": 0.45, "heat": 0.25, "lightning": 0.20, "wind": 0.10}


def _heat_score(temp_c: float | None) -> float:
    """0=hot/uncomfortable, 1=ideal."""
    if temp_c is None:
        return 0.5
    # Bell curve-ish: ideal ~26 °C, miserable ≥34.
    return max(0.0, min(1.0, 1.0 - abs(temp_c - 26.0) / 10.0))


def _wind_score(speed_kt: float | None) -> float:
    if speed_kt is None:
        return 0.7
    # Light breeze good; gusts bad.
    if speed_kt < 4:
        return 1.0
    if speed_kt < 12:
        return 0.8
    if speed_kt < 20:
        return 0.5
    return 0.2


def _rain_score_from_peak_mmh(peak_mmh: float) -> float:
    """Map peak forecast mm/h → [0,1] rain score (1 = perfect)."""
    if peak_mmh < 0.1:
        return 1.0
    if peak_mmh < 0.5:
        return 0.85
    if peak_mmh < 2.5:
        return 0.6
    if peak_mmh < 5.0:
        return 0.35
    if peak_mmh < 10.0:
        return 0.15
    return 0.05


async def _load_latest_forecast_grids(
    session: AsyncSession,
) -> list[tuple[FrameMeta, Any]]:
    """Returns a list of (meta, decoded_grid) for the latest forecast issuance.

    Empty list when no grids exist yet.
    """
    sql = text(
        """
        SELECT lead_min, width, height,
               ST_AsGeoJSON(bbox) AS bbox_geojson,
               scale, data
          FROM rain_grid_frames
         WHERE kind = 'forecast'
           AND ts = (SELECT MAX(ts) FROM rain_grid_frames WHERE kind = 'forecast')
         ORDER BY lead_min;
        """
    )
    rows = (await session.execute(sql)).mappings().all()
    out: list[tuple[FrameMeta, Any]] = []
    for r in rows:
        bbox = parse_bbox_geojson(r["bbox_geojson"])
        meta = FrameMeta(
            width=int(r["width"]),
            height=int(r["height"]),
            bbox=bbox,
            scale_mm_per_unit=float(r["scale"]),
            lead_min=int(r["lead_min"]),
        )
        # `data` is bytes (memoryview from asyncpg sometimes); coerce.
        data = r["data"]
        if not isinstance(data, (bytes, bytearray)):
            data = bytes(data)
        grid = decode_grid(data, meta.scale_mm_per_unit)
        out.append((meta, grid))
    return out


@router.get("")
async def list_parks(
    lat: float | None = Query(None, description="user latitude for distance sort"),
    lon: float | None = Query(None, description="user longitude for distance sort"),
    activity: str = Query("running"),
    limit: int = Query(20, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    # Pull parks (centroid) + nearest current temp & wind + nearest area forecast +
    # any lightning within 5 km in the last 15 min.
    sql = text(
        """
        WITH t_latest AS (
          SELECT DISTINCT ON (station_id)
                 station_id, location, value, ts
            FROM station_readings sr
            JOIN stations s ON s.id = sr.station_id
           WHERE variable = 'air_temperature' AND ts > now() - INTERVAL '30 minutes'
        ORDER BY station_id, ts DESC
        ),
        w_latest AS (
          SELECT DISTINCT ON (station_id)
                 station_id, location, value, ts
            FROM station_readings sr
            JOIN stations s ON s.id = sr.station_id
           WHERE variable = 'wind_speed' AND ts > now() - INTERVAL '30 minutes'
        ORDER BY station_id, ts DESC
        ),
        af_latest AS (
          SELECT DISTINCT ON (area_name) *
            FROM area_forecasts
           WHERE ts > now() - INTERVAL '6 hours'
        ORDER BY area_name, ts DESC
        )
        SELECT  p.id,
                p.name,
                p.category,
                ST_Y(p.centroid::geometry) AS lat,
                ST_X(p.centroid::geometry) AS lon,
                (SELECT value FROM t_latest
                  ORDER BY t_latest.location <-> p.centroid ASC LIMIT 1) AS temp_c,
                (SELECT value FROM w_latest
                  ORDER BY w_latest.location <-> p.centroid ASC LIMIT 1) AS wind_kt,
                (SELECT forecast FROM af_latest
                  ORDER BY af_latest.area_location <-> p.centroid ASC LIMIT 1) AS forecast_text,
                EXISTS (
                  SELECT 1 FROM lightning_strikes ls
                   WHERE ls.ts > now() - INTERVAL '15 minutes'
                     AND ST_DWithin(ls.location, p.centroid, 5000)
                ) AS lightning_nearby,
                CASE
                  WHEN CAST(:user_lat AS DOUBLE PRECISION) IS NOT NULL
                   AND CAST(:user_lon AS DOUBLE PRECISION) IS NOT NULL
                  THEN ST_Distance(
                         p.centroid,
                         ST_SetSRID(ST_MakePoint(
                           CAST(:user_lon AS DOUBLE PRECISION),
                           CAST(:user_lat AS DOUBLE PRECISION)
                         ), 4326)::geography
                       )
                  ELSE NULL
                END AS dist_m
          FROM parks p
        """
    )
    sql = text(sql.text + (
        " ORDER BY dist_m ASC NULLS LAST" if lat is not None and lon is not None else " ORDER BY p.name"
    ) + " LIMIT :limit;")

    rows = (
        await session.execute(
            sql,
            {"user_lat": lat, "user_lon": lon, "limit": limit},
        )
    ).mappings().all()

    # Pre-load forecast grids once (small in memory: 12 frames × 50×30).
    grids = await _load_latest_forecast_grids(session)

    weights = _activity_weights(activity)
    out: list[dict[str, Any]] = []
    for r in rows:
        plon = float(r["lon"])
        plat = float(r["lat"])

        # Per-park rain forecast at centroid.
        if grids:
            mmh: list[float] = []
            leads: list[int] = []
            for meta, g in grids:
                mmh.append(sample_bilinear(g, plon, plat, meta))
                leads.append(meta.lead_min)
            series = ForecastSeries(leads_min=leads, mmh=mmh)
            peak_mmh = series.peak_mmh()
            peak_lead = series.peak_lead_min()
            mins_to_rain = series.minutes_to_rain()
            p_rain = round(series.fraction_wet(), 3)
            rain_score = _rain_score_from_peak_mmh(peak_mmh)
            rain_source = "grid"
        else:
            peak_mmh = 0.0
            peak_lead = None
            mins_to_rain = None
            p_rain = _rain_prob_from_text(r["forecast_text"])
            rain_score = 1.0 - p_rain
            rain_source = "area_text"

        heat = _heat_score(float(r["temp_c"]) if r["temp_c"] is not None else None)
        wind = _wind_score(float(r["wind_kt"]) if r["wind_kt"] is not None else None)
        light = 0.0 if r["lightning_nearby"] else 1.0

        score = (
            weights["rain"] * rain_score
            + weights["heat"] * heat
            + weights["wind"] * wind
            + weights["lightning"] * light
        )
        score = max(0.0, min(1.0, score))

        out.append(
            {
                "id": r["id"],
                "name": r["name"],
                "category": r["category"],
                "lat": plat,
                "lon": plon,
                "distance_m": float(r["dist_m"]) if r["dist_m"] is not None else None,
                "temp_c": float(r["temp_c"]) if r["temp_c"] is not None else None,
                "wind_kt": float(r["wind_kt"]) if r["wind_kt"] is not None else None,
                "forecast_text": r["forecast_text"],
                "lightning_nearby": bool(r["lightning_nearby"]),
                "rain_prob": p_rain,
                "rain_peak_mmh": round(peak_mmh, 2),
                "rain_peak_lead_min": peak_lead,
                "minutes_to_rain": mins_to_rain,
                "rain_source": rain_source,
                "score": round(score, 3),
                "verdict": (
                    "go" if score >= 0.75
                    else "ok" if score >= 0.5
                    else "risky" if score >= 0.3
                    else "avoid"
                ),
            }
        )
    return out
