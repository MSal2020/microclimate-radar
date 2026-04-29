'use client';

/**
 * Rain layer plumbing.
 *
 * Decodes the gridder's uint8 PNG frames, applies a mm/h color ramp, and
 * caches them as HTMLCanvasElements so deck.gl's BitmapLayer can swap
 * them frame-by-frame without recomputation.
 */
import { useQuery } from '@tanstack/react-query';
import { useEffect, useMemo, useReducer, useRef } from 'react';
import { api, type GridFrame, type GridResponse } from '@/lib/api';

/** Color stops (mm/h, [r,g,b,a]). */
const RAMP: Array<[number, [number, number, number, number]]> = [
  [0.0,  [0,    0,   0,     0]],   // transparent
  [0.5,  [120, 180, 255,  90]],   // very faint blue
  [1.0,  [80,  140, 255, 130]],
  [2.5,  [60,  100, 240, 170]],
  [5.0,  [40,   60, 220, 200]],
  [10.0, [120,  20, 200, 220]],
  [20.0, [200,  20, 120, 230]],
  [40.0, [240,  60,  60, 240]],
  [80.0, [255, 200,  60, 250]],
];

function rampColor(mmh: number): [number, number, number, number] {
  if (mmh <= 0) return [0, 0, 0, 0];
  for (let i = 0; i < RAMP.length - 1; i++) {
    const [a, ca] = RAMP[i];
    const [b, cb] = RAMP[i + 1];
    if (mmh <= b) {
      const t = (mmh - a) / Math.max(1e-9, b - a);
      return [
        Math.round(ca[0] + (cb[0] - ca[0]) * t),
        Math.round(ca[1] + (cb[1] - ca[1]) * t),
        Math.round(ca[2] + (cb[2] - ca[2]) * t),
        Math.round(ca[3] + (cb[3] - ca[3]) * t),
      ];
    }
  }
  return RAMP[RAMP.length - 1][1];
}

/** Convert a base64 grayscale PNG → canvas with the rain color ramp applied. */
async function colorizeFrame(frame: GridFrame): Promise<HTMLCanvasElement> {
  const img = new Image();
  img.src = `data:image/png;base64,${frame.data_b64}`;
  await new Promise<void>((resolve, reject) => {
    img.onload = () => resolve();
    img.onerror = () => reject(new Error('frame load failed'));
  });
  const canvas = document.createElement('canvas');
  canvas.width = img.width;
  canvas.height = img.height;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('2d ctx unavailable');
  ctx.drawImage(img, 0, 0);
  const id = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const data = id.data;
  const scale = frame.scale_mm_per_unit;
  for (let i = 0; i < data.length; i += 4) {
    const v = data[i]; // grayscale
    const mmh = v * scale;
    const [r, g, b, a] = rampColor(mmh);
    data[i] = r;
    data[i + 1] = g;
    data[i + 2] = b;
    data[i + 3] = a;
  }
  ctx.putImageData(id, 0, 0);
  return canvas;
}

export interface RainFrame {
  /** Time this frame represents (observed: ts; forecast: ts + lead_min). */
  validAt: Date;
  /** Minutes from "now" (negative = past, positive = future). */
  offsetMin: number;
  /** Pre-colorised canvas. */
  canvas: HTMLCanvasElement;
  /** [west, south, east, north] for deck.gl BitmapLayer. */
  bounds: [number, number, number, number];
}

function parseBboxToBounds(geojsonStr: string): [number, number, number, number] {
  // bbox returned as a GeoJSON Polygon string; first ring's first 4 corners
  const g = JSON.parse(geojsonStr) as { coordinates: number[][][] };
  const ring = g.coordinates[0];
  let west = Infinity, south = Infinity, east = -Infinity, north = -Infinity;
  for (const [x, y] of ring) {
    if (x < west) west = x;
    if (x > east) east = x;
    if (y < south) south = y;
    if (y > north) north = y;
  }
  return [west, south, east, north];
}

/**
 * Fetch + colorize the latest observed history and forecast frames into a
 * single sorted array of `RainFrame`s. Re-runs whenever the API publishes
 * a new grid (driven by the WS hub upstream of this hook).
 */
export function useRainFrames(): { frames: RainFrame[]; latestIssuedAt: Date | null } {
  const observedQ = useQuery<GridResponse>({
    queryKey: ['grid', 'observed'],
    queryFn: () => api.gridForecast('observed'),
    refetchInterval: 5 * 60_000,
  });
  const forecastQ = useQuery<GridResponse>({
    queryKey: ['grid', 'forecast'],
    queryFn: () => api.gridForecast('forecast'),
    refetchInterval: 5 * 60_000,
  });

  // Cache: data_b64 → canvas. The b64 is unique per frame.
  const cacheRef = useRef<Map<string, HTMLCanvasElement>>(new Map());
  // Trigger render after async colorize.
  const versionRef = useRef(0);
  const [, force] = useReducerSafe();

  useEffect(() => {
    let cancelled = false;
    const all: GridFrame[] = [
      ...(observedQ.data?.frames ?? []),
      ...(forecastQ.data?.frames ?? []),
    ];
    (async () => {
      for (const f of all) {
        if (cacheRef.current.has(f.data_b64)) continue;
        try {
          const canvas = await colorizeFrame(f);
          if (cancelled) return;
          cacheRef.current.set(f.data_b64, canvas);
          versionRef.current += 1;
          force();
        } catch {
          /* skip bad frame */
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [observedQ.data, forecastQ.data, force]);

  const result = useMemo<{ frames: RainFrame[]; latestIssuedAt: Date | null }>(() => {
    const observed = observedQ.data?.frames ?? [];
    const forecast = forecastQ.data?.frames ?? [];
    const issued = forecast[0]?.ts ? new Date(forecast[0].ts) : null;

    const out: RainFrame[] = [];
    for (const f of observed) {
      const canvas = cacheRef.current.get(f.data_b64);
      if (!canvas) continue;
      const validAt = new Date(f.ts);
      const offsetMin = issued ? Math.round((validAt.getTime() - issued.getTime()) / 60_000) : 0;
      out.push({ validAt, offsetMin, canvas, bounds: parseBboxToBounds(f.bbox) });
    }
    for (const f of forecast) {
      const canvas = cacheRef.current.get(f.data_b64);
      if (!canvas) continue;
      const validAt = new Date(new Date(f.ts).getTime() + f.lead_min * 60_000);
      const offsetMin = f.lead_min;
      out.push({ validAt, offsetMin, canvas, bounds: parseBboxToBounds(f.bbox) });
    }
    out.sort((a, b) => a.validAt.getTime() - b.validAt.getTime());
    return { frames: out, latestIssuedAt: issued };
    // versionRef bumps when new canvases are added; we read it here so React knows to re-derive.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [observedQ.data, forecastQ.data, versionRef.current]);

  return result;
}

/** Find the closest frame to a target offset (minutes from "now"). */
export function pickFrame(frames: RainFrame[], targetOffsetMin: number): RainFrame | null {
  if (frames.length === 0) return null;
  let best = frames[0];
  let bestDist = Math.abs(best.offsetMin - targetOffsetMin);
  for (const f of frames) {
    const d = Math.abs(f.offsetMin - targetOffsetMin);
    if (d < bestDist) {
      best = f;
      bestDist = d;
    }
  }
  return best;
}

/** Tiny re-render trigger. */
function useReducerSafe(): [number, () => void] {
  const [v, dispatch] = useReducer((x: number) => x + 1, 0);
  return [v, dispatch as () => void];
}
