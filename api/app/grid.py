"""Rain-grid sampling helpers for the API.

Decodes uint8 PNG frames produced by the gridder and lets us sample
rainfall at arbitrary lon/lat points. Sampling is bilinear so a park
centroid that falls between cells gets a smooth value.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

import numpy as np
from PIL import Image


@dataclass(slots=True)
class FrameMeta:
    width: int
    height: int
    bbox: tuple[float, float, float, float]  # (lon_min, lat_min, lon_max, lat_max)
    scale_mm_per_unit: float
    lead_min: int


def decode_grid(data: bytes, scale: float) -> np.ndarray:
    """Return (H, W) float32 mm/h grid."""
    img = Image.open(io.BytesIO(data)).convert("L")
    return np.array(img, dtype=np.float32) * scale


def parse_bbox_geojson(geojson_str: str) -> tuple[float, float, float, float]:
    """Convert the GeoJSON Polygon string returned by ST_AsGeoJSON to bbox."""
    import json as _json

    g = _json.loads(geojson_str)
    ring = g["coordinates"][0]
    xs = [pt[0] for pt in ring]
    ys = [pt[1] for pt in ring]
    return (min(xs), min(ys), max(xs), max(ys))


def sample_bilinear(grid: np.ndarray, lon: float, lat: float, meta: FrameMeta) -> float:
    """Bilinear sample of a rain grid at a (lon, lat) point.

    Returns mm/h. Returns 0.0 for points outside the bbox.
    """
    lon_min, lat_min, lon_max, lat_max = meta.bbox
    if lon < lon_min or lon > lon_max or lat < lat_min or lat > lat_max:
        return 0.0

    # Convert lon/lat → fractional cell index. Cell *centers* sit at
    # (i + 0.5) * dx + lon_min, so subtract half a cell.
    dx = (lon_max - lon_min) / meta.width
    dy = (lat_max - lat_min) / meta.height
    fx = (lon - lon_min) / dx - 0.5
    fy = (lat - lat_min) / dy - 0.5

    fx = np.clip(fx, 0, meta.width - 1)
    fy = np.clip(fy, 0, meta.height - 1)
    x0 = int(np.floor(fx))
    y0 = int(np.floor(fy))
    x1 = min(x0 + 1, meta.width - 1)
    y1 = min(y0 + 1, meta.height - 1)
    tx = fx - x0
    ty = fy - y0

    v = (
        grid[y0, x0] * (1 - tx) * (1 - ty)
        + grid[y0, x1] * tx * (1 - ty)
        + grid[y1, x0] * (1 - tx) * ty
        + grid[y1, x1] * tx * ty
    )
    return float(v)


@dataclass(slots=True)
class ForecastSeries:
    """Per-point timeseries derived from sampling the forecast frames."""

    leads_min: list[int]
    mmh: list[float]

    def peak_mmh(self) -> float:
        return max(self.mmh) if self.mmh else 0.0

    def peak_lead_min(self) -> int | None:
        if not self.mmh:
            return None
        return self.leads_min[int(np.argmax(self.mmh))]

    def minutes_to_rain(self, threshold: float = 0.1) -> int | None:
        for lead, v in zip(self.leads_min, self.mmh):
            if v >= threshold:
                return lead
        return None

    def fraction_wet(self, threshold: float = 0.1) -> float:
        if not self.mmh:
            return 0.0
        return sum(1 for v in self.mmh if v >= threshold) / len(self.mmh)
