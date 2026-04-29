"""Singapore rainfall grid + IDW interpolation.

The grid covers a generous Singapore bbox at 1 km resolution. We use
Inverse Distance Weighting because (a) it's cheap, (b) it degrades
gracefully when a few stations are missing, and (c) it has no
hyperparameters that need training data.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Bounding box for the rain grid (lon_min, lat_min, lon_max, lat_max).
# This gives ~50 x 30 cells at ~1 km resolution.
SG_BBOX = (103.60, 1.20, 104.10, 1.50)
GRID_W = 50
GRID_H = 30


@dataclass(slots=True)
class GridSpec:
    bbox: tuple[float, float, float, float] = SG_BBOX
    width: int = GRID_W
    height: int = GRID_H

    @property
    def cell_size_deg(self) -> tuple[float, float]:
        lon_min, lat_min, lon_max, lat_max = self.bbox
        return ((lon_max - lon_min) / self.width, (lat_max - lat_min) / self.height)

    def cell_centers(self) -> tuple[np.ndarray, np.ndarray]:
        """Returns (lon_grid, lat_grid) of shape (H, W)."""
        lon_min, lat_min, lon_max, lat_max = self.bbox
        dx, dy = self.cell_size_deg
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
    """Inverse-distance-weighted interpolation of point values onto a grid.

    Returns:
        np.ndarray of shape (H, W) with the interpolated value per cell.
    """
    spec = spec or GridSpec()
    lon_g, lat_g = spec.cell_centers()  # (H, W)

    # Approximate flat-Earth distance in km — fine for SG-sized grids.
    # 1 deg lat ≈ 111 km; 1 deg lon ≈ 111 * cos(lat) km.
    mean_lat = lat_g.mean()
    km_per_deg_lat = 111.0
    km_per_deg_lon = 111.0 * np.cos(np.deg2rad(mean_lat))

    # Distance grid: (H, W, N_stations)
    dlon = (lon_g[..., None] - station_lons[None, None, :]) * km_per_deg_lon
    dlat = (lat_g[..., None] - station_lats[None, None, :]) * km_per_deg_lat
    dist = np.sqrt(dlon * dlon + dlat * dlat)
    dist = np.maximum(dist, smoothing_km)  # avoid singularities

    weights = 1.0 / np.power(dist, power)
    grid = (weights * station_values[None, None, :]).sum(axis=-1) / weights.sum(axis=-1)
    return grid.astype(np.float32)


def encode_grid_uint8(grid: np.ndarray, scale: float = 0.5) -> tuple[bytes, float]:
    """Quantise mm/h grid to uint8 PNG bytes for compact storage / transport.

    `scale` is mm/h per uint8 unit — default 0.5 means 0..127.5 mm/h fits in
    one byte, which is more than enough for any realistic SG rainfall.
    """
    from PIL import Image

    clipped = np.clip(grid / scale, 0, 255).astype(np.uint8)
    img = Image.fromarray(clipped, mode="L")
    import io

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue(), scale


def decode_grid_uint8(data: bytes, scale: float) -> np.ndarray:
    from PIL import Image
    import io

    img = Image.open(io.BytesIO(data)).convert("L")
    return np.array(img, dtype=np.float32) * scale
