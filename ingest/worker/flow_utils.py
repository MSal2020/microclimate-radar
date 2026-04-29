"""Optical-flow + semi-Lagrangian advection forecast.

This is the **baseline** nowcaster — no training required. Algorithm:

  1. Estimate dense optical flow between recent observed frames (Farneback).
  2. Average flows across the last few pairs for stability.
  3. For each forecast lead time, warp the latest grid backwards along the flow.

Surprisingly competitive at 0–60 min leads.
"""
from __future__ import annotations

import cv2
import numpy as np


def estimate_flow(prev: np.ndarray, curr: np.ndarray) -> np.ndarray:
    """Optical flow (H, W, 2) in *cells*, between two mm/h grids."""
    p8 = np.clip(prev * 8.0, 0, 255).astype(np.uint8)
    c8 = np.clip(curr * 8.0, 0, 255).astype(np.uint8)
    flow = cv2.calcOpticalFlowFarneback(
        p8, c8, None,
        pyr_scale=0.5, levels=3, winsize=9,
        iterations=3, poly_n=5, poly_sigma=1.1, flags=0,
    )
    flow[..., 0] = cv2.GaussianBlur(flow[..., 0], (5, 5), 0)
    flow[..., 1] = cv2.GaussianBlur(flow[..., 1], (5, 5), 0)
    return flow.astype(np.float32)


def advect(grid: np.ndarray, flow: np.ndarray, steps: float) -> np.ndarray:
    """Semi-Lagrangian warp: for each output cell, sample at (x - steps*flow_x, ...)."""
    h, w = grid.shape
    grid_x, grid_y = np.meshgrid(np.arange(w), np.arange(h))
    map_x = (grid_x - steps * flow[..., 0]).astype(np.float32)
    map_y = (grid_y - steps * flow[..., 1]).astype(np.float32)
    return cv2.remap(
        grid, map_x, map_y,
        interpolation=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def forecast_sequence(
    history: list[np.ndarray],
    lead_minutes: list[int],
    step_minutes: int = 5,
) -> list[np.ndarray]:
    """Produce a forecast sequence from observed grid history.

    Args:
        history: oldest → newest. Need ≥ 2 frames for actual flow; with
                 fewer we fall back to persistence.
        lead_minutes: e.g. [10, 20, ..., 120].
        step_minutes: cadence of input frames.
    """
    if len(history) < 2:
        return [history[-1].copy() for _ in lead_minutes]

    flows = []
    for i in range(max(0, len(history) - 4), len(history) - 1):
        flows.append(estimate_flow(history[i], history[i + 1]))
    flow = np.mean(flows, axis=0)

    latest = history[-1]
    return [advect(latest, flow, lead / step_minutes) for lead in lead_minutes]
