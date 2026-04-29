"""Database writer.

Uses psycopg3 directly (no ORM) for fast bulk inserts. The
worker only writes; reads happen in the FastAPI app.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterable

import psycopg
import structlog
from psycopg.rows import dict_row

from .nea import AreaForecast, LightningStrike, Reading, StationMeta

log = structlog.get_logger(__name__)


def _to_psycopg_dsn(url: str) -> str:
    """Convert a SQLAlchemy-style URL to a libpq one if needed."""
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + url[len("postgresql+asyncpg://") :]
    if url.startswith("postgresql+psycopg://"):
        return "postgresql://" + url[len("postgresql+psycopg://") :]
    return url


class Writer:
    def __init__(self, dsn: str) -> None:
        self._dsn = _to_psycopg_dsn(dsn)

    @contextmanager
    def _conn(self):
        with psycopg.connect(self._dsn, autocommit=False, row_factory=dict_row) as c:
            yield c

    # ---------- stations ----------
    def upsert_stations(self, stations: Iterable[StationMeta], variable: str) -> int:
        rows = [(s.id, s.name, s.lon, s.lat, [variable]) for s in stations]
        if not rows:
            return 0
        sql = """
        INSERT INTO stations (id, name, location, variables, first_seen, last_seen)
        VALUES (%s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s, now(), now())
        ON CONFLICT (id) DO UPDATE
            SET name      = EXCLUDED.name,
                location  = EXCLUDED.location,
                variables = (
                    SELECT ARRAY(SELECT DISTINCT unnest(stations.variables || EXCLUDED.variables))
                ),
                last_seen = now();
        """
        with self._conn() as c, c.cursor() as cur:
            cur.executemany(sql, rows)
            c.commit()
        return len(rows)

    # ---------- readings ----------
    def insert_readings(self, readings: Iterable[Reading]) -> int:
        rows = [(r.ts, r.station_id, r.variable, r.value) for r in readings]
        if not rows:
            return 0
        sql = """
        INSERT INTO station_readings (ts, station_id, variable, value)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (station_id, variable, ts) DO NOTHING;
        """
        with self._conn() as c, c.cursor() as cur:
            cur.executemany(sql, rows)
            c.commit()
        return len(rows)

    # ---------- lightning ----------
    def insert_lightning(self, strikes: Iterable[LightningStrike]) -> int:
        rows = [(s.ts, s.lon, s.lat, s.type, s.description) for s in strikes]
        if not rows:
            return 0
        sql = """
        INSERT INTO lightning_strikes (ts, location, type, description)
        VALUES (%s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s, %s);
        """
        with self._conn() as c, c.cursor() as cur:
            cur.executemany(sql, rows)
            c.commit()
        return len(rows)

    # ---------- area forecasts ----------
    def upsert_area_forecasts(self, forecasts: Iterable[AreaForecast]) -> int:
        rows = [
            (f.ts, f.valid_from, f.valid_to, f.area_name, f.lon, f.lat, f.forecast)
            for f in forecasts
        ]
        if not rows:
            return 0
        sql = """
        INSERT INTO area_forecasts (ts, valid_from, valid_to, area_name, area_location, forecast)
        VALUES (%s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s)
        ON CONFLICT (ts, area_name) DO UPDATE
          SET valid_from = EXCLUDED.valid_from,
              valid_to   = EXCLUDED.valid_to,
              forecast   = EXCLUDED.forecast;
        """
        with self._conn() as c, c.cursor() as cur:
            cur.executemany(sql, rows)
            c.commit()
        return len(rows)
