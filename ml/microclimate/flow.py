"""Optical-flow + semi-Lagrangian advection nowcaster.

This is the **baseline** model that runs on day 1 with no training
data. Algorithm:

  1. Estimate the velocity field between the two most recent observed
     grids using Farneback dense optical flow.
  2. Smooth the velocity (mean over a few flow estimates if available).
  3. Roll forward by warping the latest grid backwards along the flow
     for each lead time (semi-Lagrangian).

It's surprisingly competitive for 0–60 min lead times.
"""
from __future__ import annotations

import numpy as np

# OpenCV is heavy; import lazily so we don't pay the cost just for unit
# tests that touch the grid module.


def estimate_flow(prev: np.ndarray, curr: np.ndarray) -> np.ndarray:
    """Return optical flow array of shape (H, W, 2): (dx, dy) in cells."""
    import cv2

    # Normalise to uint8 for Farneback; mm/h → 0..255 with a soft cap.
    p8 = np.clip(prev * 8.0, 0, 255).astype(np.uint8)
    c8 = np.clip(curr * 8.0, 0, 255).astype(np.uint8)
    flow = cv2.calcOpticalFlowFarneback(
        p8, c8, None,
        pyr_scale=0.5, levels=3, winsize=9,
        iterations=3, poly_n=5, poly_sigma=1.1, flags=0,
    )
    # Light smoothing — rain fields are noisy.
    flow[..., 0] = cv2.GaussianBlur(flow[..., 0], (5, 5), 0)
    flow[..., 1] = cv2.GaussianBlur(flow[..., 1], (5, 5), 0)
    return flow.astype(np.float32)


def advect(grid: np.ndarray, flow: np.ndarray, steps: int) -> np.ndarray:
    """Warp `grid` `steps` time-steps forward along `flow`.

    Semi-Lagrangian: for each output cell, sample the source grid at
    (x - steps*flow_x, y - steps*flow_y).
    """
    import cv2

    h, w = grid.shape
    grid_x, grid_y = np.meshgrid(np.arange(w), np.arange(h))
    map_x = (grid_x - steps * flow[..., 0]).astype(np.float32)
    map_y = (grid_y - steps * flow[..., 1]).astype(np.float32)
    return cv2.remap(grid, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def forecast_sequence(
    history: list[np.ndarray],
    lead_minutes: list[int],
    step_minutes: int = 5,
) -> list[np.ndarray]:
    """Produce a forecast sequence from observed grid history.

    Args:
        history: list of (H, W) float32 grids, oldest → newest. Need ≥ 2.
        lead_minutes: e.g. [10, 20, 30, ..., 120].
        step_minutes: cadence of the input frames.
    Returns:
        List of (H, W) forecast grids, one per lead time.
    """
    if len(history) < 2:
        # Persistence forecast: just repeat the latest frame.
        return [history[-1].copy() for _ in lead_minutes]

    # Average flow over the last few pairs (more stable).
    flows = []
    for i in range(max(0, len(history) - 4), len(history) - 1):
        flows.append(estimate_flow(history[i], history[i + 1]))
    flow = np.mean(flows, axis=0)

    latest = history[-1]
    out = []
    for lead in lead_minutes:
        steps = lead / step_minutes
        out.append(advect(latest, flow, steps))
    return out
