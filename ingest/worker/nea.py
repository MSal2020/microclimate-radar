"""Thin async wrapper around the NEA / data.gov.sg realtime endpoints.

Each method returns a normalised list of dicts so the writer layer
doesn't care which endpoint the data came from. The raw JSON shape
from NEA varies slightly per dataset, so we flatten it here.

Reference (no auth required):
  https://data.gov.sg/dataset/realtime-weather-readings
  https://api-open.data.gov.sg/v2/real-time/api/...
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
import structlog
from dateutil import parser as dtparser
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

log = structlog.get_logger(__name__)


@dataclass(slots=True)
class StationMeta:
    id: str
    name: str
    lat: float
    lon: float


@dataclass(slots=True)
class Reading:
    ts: datetime
    station_id: str
    variable: str
    value: float


@dataclass(slots=True)
class LightningStrike:
    ts: datetime
    lat: float
    lon: float
    type: str | None
    description: str | None


@dataclass(slots=True)
class AreaForecast:
    ts: datetime
    valid_from: datetime
    valid_to: datetime
    area_name: str
    lat: float
    lon: float
    forecast: str


_RETRY = dict(
    stop=stop_after_attempt(4),
    wait=wait_exponential(multiplier=1, min=1, max=15),
    retry=retry_if_exception_type((httpx.HTTPError,)),
    reraise=True,
)


class NeaClient:
    """Async NEA client.

    Supports both:
      - v2 (current):  https://api-open.data.gov.sg/v2/real-time/api
      - v1 (legacy):   https://api.data.gov.sg/v1/environment
    The shape is auto-detected from the base URL.
    """

    # Maps: variable name → endpoint path
    _SCALAR_ENDPOINTS = {
        "air_temperature": "/air-temperature",
        "rainfall": "/rainfall",
        "relative_humidity": "/relative-humidity",
        "wind_speed": "/wind-speed",
        "wind_direction": "/wind-direction",
    }

    def __init__(self, base_url: str, timeout: float = 15.0) -> None:
        self._base = base_url.rstrip("/")
        self._is_v2 = "v2/real-time" in self._base
        self._client = httpx.AsyncClient(timeout=timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    # ---------- internal ----------
    @retry(**_RETRY)
    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self._base}{path}"
        r = await self._client.get(url, params=params)
        r.raise_for_status()
        return r.json()

    @staticmethod
    def _parse_ts(s: str) -> datetime:
        # NEA returns ISO-8601 like "2024-01-15T12:34:56+08:00"
        return dtparser.isoparse(s)

    # ---------- public ----------
    async def fetch_scalar(self, variable: str) -> tuple[list[StationMeta], list[Reading]]:
        """Fetch the latest snapshot for a scalar variable.

        Returns (station_metadata, readings). Station metadata is included
        on every response, which lets us upsert the stations table cheaply.
        """
        path = self._SCALAR_ENDPOINTS[variable]
        payload = await self._get(path)
        if self._is_v2:
            return self._parse_scalar_v2(variable, payload)
        return self._parse_scalar_v1(variable, payload)

    def _parse_scalar_v1(
        self, variable: str, payload: dict[str, Any]
    ) -> tuple[list[StationMeta], list[Reading]]:
        stations_raw = payload.get("metadata", {}).get("stations", [])
        stations = [
            StationMeta(
                id=s["id"],
                name=s["name"],
                lat=float(s["location"]["latitude"]),
                lon=float(s["location"]["longitude"]),
            )
            for s in stations_raw
        ]
        readings: list[Reading] = []
        for item in payload.get("items", []):
            ts = self._parse_ts(item["timestamp"])
            for r in item.get("readings", []):
                try:
                    readings.append(
                        Reading(
                            ts=ts,
                            station_id=r["station_id"],
                            variable=variable,
                            value=float(r["value"]),
                        )
                    )
                except (KeyError, TypeError, ValueError):
                    log.warning("bad_reading", variable=variable, raw=r)
        return stations, readings

    def _parse_scalar_v2(
        self, variable: str, payload: dict[str, Any]
    ) -> tuple[list[StationMeta], list[Reading]]:
        """v2 schema:
        { code, errorMsg, data: {
            stations: [{id, deviceId, name, location:{latitude,longitude}}],
            readings: [{timestamp, data:[{stationId, value}]}],
            readingType, readingUnit
        }}
        """
        data = payload.get("data") or {}
        stations = [
            StationMeta(
                id=s["id"],
                name=s["name"],
                lat=float(s["location"]["latitude"]),
                lon=float(s["location"]["longitude"]),
            )
            for s in data.get("stations", [])
            if s.get("location")
        ]
        readings: list[Reading] = []
        for entry in data.get("readings", []):
            ts = self._parse_ts(entry["timestamp"])
            for r in entry.get("data", []):
                try:
                    readings.append(
                        Reading(
                            ts=ts,
                            station_id=r["stationId"],
                            variable=variable,
                            value=float(r["value"]),
                        )
                    )
                except (KeyError, TypeError, ValueError):
                    log.warning("bad_reading", variable=variable, raw=r)
        return stations, readings

    async def fetch_lightning(self) -> list[LightningStrike]:
        """NEA lightning. v1 schema:
        items[].records[].datetime / type / description / location{latitude,longitude}

        v2 endpoint is currently public-stub-only (returns no data); we
        therefore call v1 directly even when the rest of the client is
        on v2. If v1 also blocks, callers will simply see zero strikes.
        """
        # Lightning has no public v2 endpoint at the moment, so always try v1.
        url = "https://api.data.gov.sg/v1/environment/lightning"
        try:
            r = await self._client.get(url)
            r.raise_for_status()
            payload = r.json()
        except httpx.HTTPError as e:
            status = getattr(getattr(e, "response", None), "status_code", "n/a")
            log.warning("lightning_endpoint_error", status=status)
            return []

        out: list[LightningStrike] = []
        for item in payload.get("items", []):
            for rec in item.get("records", []):
                try:
                    out.append(
                        LightningStrike(
                            ts=self._parse_ts(rec["datetime"]),
                            lat=float(rec["location"]["latitude"]),
                            lon=float(rec["location"]["longitude"]),
                            type=rec.get("type"),
                            description=rec.get("description"),
                        )
                    )
                except (KeyError, TypeError, ValueError):
                    log.warning("bad_lightning_record", raw=rec)
        return out

    async def fetch_area_forecast(self) -> list[AreaForecast]:
        """The 2-hour area forecast. Issued every 30 min.

        v1 path: /2-hour-weather-forecast      (root has area_metadata + items)
        v2 path: /two-hr-forecast              (same shape under data.{...})
        """
        path = "/two-hr-forecast" if self._is_v2 else "/2-hour-weather-forecast"
        payload = await self._get(path)
        root = payload.get("data") if self._is_v2 else payload
        if not root:
            return []

        area_locs: dict[str, tuple[float, float]] = {}
        for a in root.get("area_metadata", []):
            try:
                area_locs[a["name"]] = (
                    float(a["label_location"]["latitude"]),
                    float(a["label_location"]["longitude"]),
                )
            except (KeyError, TypeError, ValueError):
                continue

        out: list[AreaForecast] = []
        for item in root.get("items", []):
            ts = self._parse_ts(item.get("update_timestamp") or item.get("timestamp"))
            valid = item.get("valid_period", {})
            try:
                v_from = self._parse_ts(valid["start"])
                v_to = self._parse_ts(valid["end"])
            except (KeyError, TypeError, ValueError):
                continue
            for f in item.get("forecasts", []):
                name = f.get("area")
                loc = area_locs.get(name)
                if not name or not loc:
                    continue
                out.append(
                    AreaForecast(
                        ts=ts,
                        valid_from=v_from,
                        valid_to=v_to,
                        area_name=name,
                        lat=loc[0],
                        lon=loc[1],
                        forecast=f.get("forecast", ""),
                    )
                )
        return out
