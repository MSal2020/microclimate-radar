"""Singapore rainfall grid utilities (IDW + uint8 PNG quantisation).

This is a self-contained copy of `ml/microclimate/grid.py` so the
ingest container doesn't need to depend on the wider ML package.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

import numpy as np
from PIL import Image


# Bounding box for the rain grid (lon_min, lat_min, lon_max, lat_max).
# 50 x 30 cells at ~1 km resolution covers the whole of Singapore.
SG_BBOX = (103.60, 1.20, 104.10, 1.50)
GRID_W = 50
GRID_H = 30


@dataclass(slots=True)
class GridSpec:
    bbox: tuple[float, float, float, float] = SG_BBOX
    width: int = GRID_W
    height: int = GRID_H

    def cell_centers(self) -> tuple[np.ndarray, np.ndarray]:
        lon_min, lat_min, lon_max, lat_max = self.bbox
        dx = (lon_max - lon_min) / self.width
        dy = (lat_max - lat_min) / self.height
        lons = lon_min + (np.arange(self.width) + 0.5) * dx
        lats = lat_min + (np.arange(self.height) + 0.5) * dy
        return np.meshgrid(lons, lats)  # both (H, W)


def idw_grid(
    station_lons: np.ndarray,
    station_lats: np.ndarray,
    station_values: np.ndarray,
    spec: GridSpec | None = None,
    power: float = 2.0,
    smoothing_km: float = 1.5,
) -> np.ndarray:
    """Inverse-distance-weighted interpolation of point values onto a grid."""
    spec = spec or GridSpec()
    lon_g, lat_g = spec.cell_centers()  # (H, W)

    mean_lat = float(lat_g.mean())
    km_per_deg_lat = 111.0
    km_per_deg_lon = 111.0 * np.cos(np.deg2rad(mean_lat))

    # Distance grid: (H, W, N)
    dlon = (lon_g[..., None] - station_lons[None, None, :]) * km_per_deg_lon
    dlat = (lat_g[..., None] - station_lats[None, None, :]) * km_per_deg_lat
    dist = np.sqrt(dlon * dlon + dlat * dlat)
    dist = np.maximum(dist, smoothing_km)

    weights = 1.0 / np.power(dist, power)
    grid = (weights * station_values[None, None, :]).sum(axis=-1) / weights.sum(axis=-1)
    return grid.astype(np.float32)


def encode_grid_uint8(grid: np.ndarray, scale: float = 0.5) -> bytes:
    """Quantise mm/h grid → uint8 → PNG bytes. `scale` is mm/h per byte unit."""
    clipped = np.clip(grid / scale, 0, 255).astype(np.uint8)
    img = Image.fromarray(clipped, mode="L")
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def decode_grid_uint8(data: bytes, scale: float) -> np.ndarray:
    img = Image.open(io.BytesIO(data)).convert("L")
    return np.array(img, dtype=np.float32) * scale


def bbox_polygon_wkt(spec: GridSpec | None = None) -> str:
    """Return the bbox as a WKT polygon (used by PostGIS bbox column)."""
    spec = spec or GridSpec()
    lon_min, lat_min, lon_max, lat_max = spec.bbox
    coords = [
        (lon_min, lat_min),
        (lon_max, lat_min),
        (lon_max, lat_max),
        (lon_min, lat_max),
        (lon_min, lat_min),
    ]
    s = ", ".join(f"{x} {y}" for x, y in coords)
    return f"POLYGON(({s}))"
