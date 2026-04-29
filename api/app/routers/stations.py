"""GET /api/stations
Returns metadata for all known weather stations along with their
most recent reading per variable.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session

router = APIRouter(prefix="/api/stations", tags=["stations"])


@router.get("")
async def list_stations(session: AsyncSession = Depends(get_session)) -> list[dict[str, Any]]:
    sql = text(
        """
        WITH latest AS (
          SELECT DISTINCT ON (station_id, variable)
                 station_id, variable, ts, value
            FROM station_readings
           WHERE ts > now() - INTERVAL '1 hour'
        ORDER BY station_id, variable, ts DESC
        )
        SELECT  s.id,
                s.name,
                ST_Y(s.location::geometry) AS lat,
                ST_X(s.location::geometry) AS lon,
                s.variables,
                COALESCE(
                  jsonb_object_agg(latest.variable,
                    jsonb_build_object('ts', latest.ts, 'value', latest.value))
                  FILTER (WHERE latest.variable IS NOT NULL),
                  '{}'::jsonb
                ) AS latest
          FROM stations s
          LEFT JOIN latest ON latest.station_id = s.id
         GROUP BY s.id
         ORDER BY s.id;
        """
    )
    rows = (await session.execute(sql)).mappings().all()
    return [dict(r) for r in rows]
