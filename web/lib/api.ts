// Tiny typed wrapper around fetch. Server URL comes from env so we can
// point the same bundle at staging / prod / Azure later.
const BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? 'http://localhost:8000';

async function get<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`${BASE}${path}`, {
    cache: 'no-store',
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
  });
  if (!r.ok) {
    throw new Error(`${path} → ${r.status} ${r.statusText}`);
  }
  return (await r.json()) as T;
}

// ---------- Types ----------
export interface Station {
  id: string;
  name: string;
  lat: number;
  lon: number;
  variables: string[];
  latest: Record<string, { ts: string; value: number }>;
}

export interface NowSummary {
  as_of: string;
  variables: Record<
    string,
    { stations: number; avg: number | null; min: number | null; max: number | null; latest_ts: string | null }
  >;
}

export interface HistoryPoint {
  ts: string;
  station_id: string;
  value: number;
}

export interface AreaForecast {
  area: string;
  lat: number;
  lon: number;
  forecast: string;
  valid_from: string | null;
  valid_to: string | null;
  issued_at: string | null;
}

export interface Park {
  id: number;
  name: string;
  category: string | null;
  lat: number;
  lon: number;
  distance_m: number | null;
  temp_c: number | null;
  wind_kt: number | null;
  forecast_text: string | null;
  lightning_nearby: boolean;
  rain_prob: number;
  /** Peak mm/h forecast over the next 2 h at this park's centroid. */
  rain_peak_mmh: number;
  /** Minutes from "now" when the peak rain is forecast. */
  rain_peak_lead_min: number | null;
  /** Minutes until rainfall first crosses 0.1 mm/h. null = stays dry. */
  minutes_to_rain: number | null;
  /** 'grid' = sampled from gridded nowcast; 'area_text' = NEA text fallback. */
  rain_source: 'grid' | 'area_text';
  score: number;
  verdict: 'go' | 'ok' | 'risky' | 'avoid';
}

export interface LightningStrike {
  ts: string;
  lat: number;
  lon: number;
  type: string | null;
  description: string | null;
}

export interface GridFrame {
  ts: string;
  lead_min: number;
  width: number;
  height: number;
  bbox: string; // GeoJSON polygon
  scale_mm_per_unit: number;
  data_b64: string;
}
export interface GridResponse {
  as_of: string;
  model?: string;
  frames: GridFrame[];
}

// ---------- Calls ----------
export const api = {
  stations: () => get<Station[]>('/api/stations'),
  now: () => get<NowSummary>('/api/now'),
  history: (variable: string, minutes = 60, bucketMinutes = 5) =>
    get<HistoryPoint[]>(
      `/api/now/history?variable=${encodeURIComponent(variable)}&minutes=${minutes}&bucket_minutes=${bucketMinutes}`,
    ),
  lightning: (minutes = 30) => get<LightningStrike[]>(`/api/now/lightning?minutes=${minutes}`),
  areaForecast: () => get<AreaForecast[]>('/api/forecast/area'),
  gridForecast: (kind: 'observed' | 'forecast' = 'forecast', model?: string) =>
    get<GridResponse>(
      `/api/forecast/grid?kind=${kind}${model ? `&model=${encodeURIComponent(model)}` : ''}`,
    ),
  parks: (params: { lat?: number; lon?: number; activity?: string; limit?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.lat !== undefined) q.set('lat', String(params.lat));
    if (params.lon !== undefined) q.set('lon', String(params.lon));
    if (params.activity) q.set('activity', params.activity);
    if (params.limit) q.set('limit', String(params.limit));
    const s = q.toString();
    return get<Park[]>(`/api/parks${s ? `?${s}` : ''}`);
  },
  onemapToken: () => get<{ token: string }>('/api/onemap/token'),
};
