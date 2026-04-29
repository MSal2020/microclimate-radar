"""Build (input, target) sequences from the rainfall hypertable.

Each example is:
  - input:  T_in consecutive frames at 5-min cadence
  - target: T_out frames at 10-min cadence, starting 5 min after input end

The dataset rebuilds grids on the fly from `station_readings_5m` because
storing every 5-min grid in PNG form for >1 month is wasteful.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np

from .grid import GridSpec, idw_grid


@dataclass(slots=True)
class SeqSpec:
    t_in: int = 4              # frames in
    t_out: int = 12            # frames out
    in_step_min: int = 5
    out_step_min: int = 10


def build_sequence(
    fetch_grid_at: callable,  # type: ignore[type-arg]  # (datetime) -> np.ndarray | None
    end_time: datetime,
    seq: SeqSpec | None = None,
) -> tuple[np.ndarray, np.ndarray] | None:
    """Construct one (X, Y) example.

    Args:
        fetch_grid_at: callable that returns the (H, W) grid at a given timestamp,
                       or None if data is missing for that bucket.
        end_time: timestamp of the *last* input frame.
    Returns:
        (X, Y) where X has shape (T_in, H, W) and Y has shape (T_out, H, W),
        or None if any required frame is missing.
    """
    seq = seq or SeqSpec()

    in_times = [end_time - timedelta(minutes=seq.in_step_min * i) for i in reversed(range(seq.t_in))]
    out_times = [end_time + timedelta(minutes=seq.out_step_min * (i + 1)) for i in range(seq.t_out)]

    in_frames = [fetch_grid_at(t) for t in in_times]
    out_frames = [fetch_grid_at(t) for t in out_times]
    if any(f is None for f in in_frames + out_frames):
        return None

    X = np.stack(in_frames, axis=0).astype(np.float32)
    Y = np.stack(out_frames, axis=0).astype(np.float32)
    return X, Y


def make_grid_fetcher(conn, spec: GridSpec | None = None):
    """Return a fn (ts → grid) that bucket-aligns to 5 min and runs IDW."""
    spec = spec or GridSpec()

    def fetcher(ts: datetime) -> np.ndarray | None:
        # Round down to nearest 5-min bucket.
        bucket = ts.replace(second=0, microsecond=0)
        bucket -= timedelta(minutes=bucket.minute % 5)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ST_X(s.location::geometry), ST_Y(s.location::geometry), sr.value
                  FROM station_readings_5m sr
                  JOIN stations s ON s.id = sr.station_id
                 WHERE sr.bucket = %s AND sr.variable = 'rainfall';
                """,
                (bucket,),
            )
            rows = cur.fetchall()
        if len(rows) < 5:
            return None
        lons = np.array([r[0] for r in rows], dtype=np.float32)
        lats = np.array([r[1] for r in rows], dtype=np.float32)
        vals = np.array([r[2] for r in rows], dtype=np.float32)
        return idw_grid(lons, lats, vals, spec=spec)

    return fetcher
