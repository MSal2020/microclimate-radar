"""Gridder job: turn point readings into 1km observed + 12-frame forecast grids.

Schedule: every 5 min.

Flow:
  1. Bucket-align "now" to the nearest 5-min boundary.
  2. Pull rainfall readings from station_readings averaged into that bucket.
  3. IDW interpolate → observed grid (mm/h).
  4. Save as `kind='observed', lead_min=0, model='idw'`.
  5. Pull last N observed grids (last 30 min) → optical-flow → 12 forecast frames.
  6. Save as `kind='forecast', lead_min=10..120, model='optical_flow'`.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Iterable

import numpy as np
import psycopg
import structlog

from .config import settings
from .flow_utils import forecast_sequence
from .grid_utils import GridSpec, bbox_polygon_wkt, encode_grid_uint8, decode_grid_uint8, idw_grid
from .writer import _to_psycopg_dsn

log = structlog.get_logger(__name__)

GRID_SPEC = GridSpec()
SCALE_MM_PER_UNIT = 0.5            # uint8 quantisation
HISTORY_FRAMES = 4                 # used for optical flow
LEAD_MINUTES = list(range(10, 121, 10))   # 10, 20, ..., 120


def _round_to_bucket(ts: datetime, minutes: int = 5) -> datetime:
    ts = ts.astimezone(timezone.utc)
    floor_min = (ts.minute // minutes) * minutes
    return ts.replace(minute=floor_min, second=0, microsecond=0)


def _fetch_rainfall_for_bucket(
    cur: psycopg.Cursor, bucket: datetime
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (lons, lats, values) for stations with a reading in that 5-min bucket."""
    cur.execute(
        """
        SELECT ST_X(s.location::geometry) AS lon,
               ST_Y(s.location::geometry) AS lat,
               AVG(sr.value)              AS value
          FROM station_readings sr
          JOIN stations s ON s.id = sr.station_id
         WHERE sr.variable = 'rainfall'
           AND sr.ts >= %s AND sr.ts < %s
         GROUP BY s.id, s.location
         HAVING COUNT(*) > 0;
        """,
        (bucket, bucket + timedelta(minutes=5)),
    )
    rows = cur.fetchall()
    if not rows:
        return np.array([]), np.array([]), np.array([])
    lons = np.array([r[0] for r in rows], dtype=np.float32)
    lats = np.array([r[1] for r in rows], dtype=np.float32)
    vals = np.array([float(r[2]) for r in rows], dtype=np.float32)
    return lons, lats, vals


def _save_frame(
    cur: psycopg.Cursor,
    ts: datetime,
    grid: np.ndarray,
    kind: str,
    lead_min: int,
    model: str,
) -> None:
    data = encode_grid_uint8(grid, scale=SCALE_MM_PER_UNIT)
    cur.execute(
        """
        INSERT INTO rain_grid_frames
            (ts, kind, lead_min, width, height, bbox, scale, data, model)
        VALUES
            (%s, %s, %s, %s, %s, ST_GeomFromText(%s, 4326), %s, %s, %s)
        ON CONFLICT (ts, kind, lead_min, model) DO UPDATE
          SET width = EXCLUDED.width,
              height = EXCLUDED.height,
              bbox = EXCLUDED.bbox,
              scale = EXCLUDED.scale,
              data = EXCLUDED.data;
        """,
        (
            ts,
            kind,
            lead_min,
            grid.shape[1],
            grid.shape[0],
            bbox_polygon_wkt(GRID_SPEC),
            SCALE_MM_PER_UNIT,
            data,
            model,
        ),
    )


def _load_recent_observed(
    cur: psycopg.Cursor, end_bucket: datetime, n: int
) -> list[tuple[datetime, np.ndarray]]:
    """Return up to `n` most recent observed frames (oldest first)."""
    cur.execute(
        """
        SELECT ts, data, scale
          FROM rain_grid_frames
         WHERE kind = 'observed' AND model = 'idw' AND ts <= %s
         ORDER BY ts DESC
         LIMIT %s;
        """,
        (end_bucket, n),
    )
    rows = cur.fetchall()
    out: list[tuple[datetime, np.ndarray]] = []
    for ts, data, scale in reversed(rows):  # oldest → newest
        # `data` may come back as memoryview/bytes
        b = bytes(data) if not isinstance(data, bytes) else data
        out.append((ts, decode_grid_uint8(b, float(scale))))
    return out


def run_once(now: datetime | None = None) -> dict[str, int]:
    """Single iteration. Returns small stats dict for logging."""
    now = now or datetime.now(timezone.utc)
    # Use the most recently *completed* 5-min bucket. NEA publishes rainfall
    # at the start of the window, so e.g. at 17:27 we want the 17:20 bucket
    # (covers 17:20:00–17:24:59).
    bucket = _round_to_bucket(now - timedelta(minutes=5))

    dsn = _to_psycopg_dsn(settings.sync_database_url)
    with psycopg.connect(dsn, autocommit=False) as conn, conn.cursor() as cur:
        lons, lats, vals = _fetch_rainfall_for_bucket(cur, bucket)
        if lons.size < 5:
            log.warning("gridder_skip_insufficient_stations", n=int(lons.size), bucket=bucket.isoformat())
            return {"observed": 0, "forecast": 0}

        observed = idw_grid(lons, lats, vals, spec=GRID_SPEC)
        _save_frame(cur, bucket, observed, kind="observed", lead_min=0, model="idw")

        history = _load_recent_observed(cur, bucket, HISTORY_FRAMES)
        forecasts = forecast_sequence(
            [g for _, g in history],
            lead_minutes=LEAD_MINUTES,
            step_minutes=5,
        )
        for lead, g in zip(LEAD_MINUTES, forecasts, strict=True):
            _save_frame(cur, bucket, g, kind="forecast", lead_min=lead, model="optical_flow")

        conn.commit()

    log.info(
        "gridder_ok",
        bucket=bucket.isoformat(),
        stations=int(lons.size),
        history=len(history),
        leads=len(forecasts),
    )
    return {"observed": 1, "forecast": len(forecasts)}
