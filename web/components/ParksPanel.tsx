'use client';

import { useEffect, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Bike, Footprints, Trees, Baby, MapPin, AlertTriangle, Layers } from 'lucide-react';
import { api, type Park } from '@/lib/api';
import { useApp, type Activity } from '@/lib/store';

const ACTIVITIES: { id: Activity; label: string; Icon: React.ComponentType<{ className?: string }> }[] = [
  { id: 'running', label: 'Running', Icon: Footprints },
  { id: 'cycling', label: 'Cycling', Icon: Bike },
  { id: 'picnic', label: 'Picnic', Icon: Trees },
  { id: 'kids', label: 'Kids', Icon: Baby },
];

const VERDICT_BG: Record<Park['verdict'], string> = {
  go: 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300',
  ok: 'bg-lime-500/15 border-lime-500/40 text-lime-300',
  risky: 'bg-amber-500/15 border-amber-500/40 text-amber-300',
  avoid: 'bg-red-500/15 border-red-500/40 text-red-300',
};

const VERDICT_DOT: Record<Park['verdict'], string> = {
  go: 'bg-emerald-400',
  ok: 'bg-lime-400',
  risky: 'bg-amber-400',
  avoid: 'bg-red-400',
};

export function ParksPanel() {
  const {
    activity,
    setActivity,
    userLat,
    userLon,
    setUserLocation,
    showRain,
    showWind,
    showLightning,
    showStations,
    showParks,
    toggleLayer,
  } = useApp();

  // Try to get geolocation once on mount.
  useEffect(() => {
    if (userLat !== null) return;
    if (!('geolocation' in navigator)) return;
    navigator.geolocation.getCurrentPosition(
      (pos) => setUserLocation(pos.coords.latitude, pos.coords.longitude),
      () => {},
      { enableHighAccuracy: false, maximumAge: 60_000, timeout: 5_000 },
    );
  }, [userLat, setUserLocation]);

  const parksQ = useQuery({
    queryKey: ['parks', activity, userLat, userLon],
    queryFn: () =>
      api.parks({ activity, lat: userLat ?? undefined, lon: userLon ?? undefined, limit: 20 }),
    refetchInterval: 60_000,
  });

  const sorted = useMemo(() => {
    return [...(parksQ.data ?? [])].sort((a, b) => {
      if (b.score !== a.score) return b.score - a.score;
      // Tiebreak by distance when available, else by name.
      const da = a.distance_m ?? Number.POSITIVE_INFINITY;
      const db = b.distance_m ?? Number.POSITIVE_INFINITY;
      if (da !== db) return da - db;
      return a.name.localeCompare(b.name);
    });
  }, [parksQ.data]);

  return (
    <aside className="absolute top-24 right-4 bottom-24 z-10 w-[340px] hidden md:flex flex-col gap-3">
      {/* Activity picker */}
      <div className="glass rounded-2xl p-3 shadow-lg">
        <div className="text-xs uppercase tracking-wider text-slate-400 mb-2">Activity</div>
        <div className="grid grid-cols-4 gap-2">
          {ACTIVITIES.map(({ id, label, Icon }) => {
            const on = activity === id;
            return (
              <button
                key={id}
                onClick={() => setActivity(id)}
                className={[
                  'flex flex-col items-center gap-1 py-2 rounded-xl border transition',
                  on
                    ? 'bg-sky-500/20 border-sky-400/60 text-sky-100'
                    : 'bg-slate-800/50 border-slate-700/60 text-slate-300 hover:bg-slate-700/40',
                ].join(' ')}
                title={label}
              >
                <Icon className="w-4 h-4" />
                <span className="text-[11px]">{label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Layer toggles */}
      <div className="glass rounded-2xl p-3 shadow-lg">
        <div className="flex items-center gap-2 text-xs uppercase tracking-wider text-slate-400 mb-2">
          <Layers className="w-3.5 h-3.5" /> Layers
        </div>
        <div className="grid grid-cols-2 gap-2 text-xs">
          <LayerToggle label="Rain"      on={showRain}      onClick={() => toggleLayer('showRain')} />
          <LayerToggle label="Wind"      on={showWind}      onClick={() => toggleLayer('showWind')} />
          <LayerToggle label="Lightning" on={showLightning} onClick={() => toggleLayer('showLightning')} />
          <LayerToggle label="Parks"     on={showParks}     onClick={() => toggleLayer('showParks')} />
          <LayerToggle label="Stations"  on={showStations}  onClick={() => toggleLayer('showStations')} />
        </div>
      </div>

      {/* Parks list */}
      <div className="glass rounded-2xl shadow-lg flex-1 flex flex-col overflow-hidden">
        <div className="p-3 pb-2 flex items-center justify-between">
          <div>
            <div className="text-sm font-semibold">Best parks</div>
            <div className="text-[11px] text-slate-400">
              {userLat !== null ? 'sorted by score · near you' : 'sorted by score'}
            </div>
          </div>
          {parksQ.isError && (
            <span className="text-amber-warn flex items-center gap-1 text-xs">
              <AlertTriangle className="w-3 h-3" /> error
            </span>
          )}
        </div>

        <ol className="px-2 pb-2 overflow-y-auto flex-1 space-y-1.5">
          {parksQ.isLoading && (
            <li className="text-xs text-slate-400 px-2 py-3">Loading parks…</li>
          )}
          {sorted.length === 0 && !parksQ.isLoading && (
            <li className="text-xs text-slate-400 px-2 py-3">
              No parks loaded yet — make sure the backend has imported the parks dataset.
            </li>
          )}
          {sorted.map((p) => (
            <li
              key={p.id}
              className={[
                'rounded-xl border px-3 py-2 flex items-start gap-2',
                VERDICT_BG[p.verdict],
              ].join(' ')}
            >
              <span className={['w-2.5 h-2.5 mt-1.5 rounded-full', VERDICT_DOT[p.verdict]].join(' ')} />
              <div className="flex-1 min-w-0">
                <div className="text-sm font-medium text-slate-100 truncate">{toTitle(p.name)}</div>
                <div className="text-[11px] text-slate-400 flex flex-wrap gap-x-2">
                  {p.distance_m !== null && (
                    <span className="flex items-center gap-1">
                      <MapPin className="w-3 h-3" /> {(p.distance_m / 1000).toFixed(1)} km
                    </span>
                  )}
                  {p.rain_source === 'grid' ? (
                    p.minutes_to_rain !== null ? (
                      <span className="text-amber-300">
                        rain in {p.minutes_to_rain}m · peak {p.rain_peak_mmh.toFixed(1)} mm/h
                      </span>
                    ) : (
                      <span>dry · peak {p.rain_peak_mmh.toFixed(1)} mm/h</span>
                    )
                  ) : (
                    <span title="No grid yet — text-based estimate">
                      rain {(p.rain_prob * 100).toFixed(0)}%
                    </span>
                  )}
                  {p.temp_c !== null && <span>{p.temp_c.toFixed(1)}°C</span>}
                  {p.lightning_nearby && <span className="text-red-300">⚡ near</span>}
                </div>
              </div>
              <div className="text-right">
                <div className="text-base font-bold tabular-nums">
                  {Math.round(p.score * 100)}
                </div>
                <div className="text-[10px] uppercase tracking-wider opacity-80">{p.verdict}</div>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </aside>
  );
}

/** Title-case OneMap names like "WINDSOR NATURE PARK" → "Windsor Nature Park". */
function toTitle(name: string): string {
  return name
    .toLowerCase()
    .replace(/\b([a-z])/g, (m) => m.toUpperCase())
    // Common abbreviations stay capitalised.
    .replace(/\bPg\b/g, 'PG')
    .replace(/\bPk\b/g, 'Park')
    .replace(/\bGdn\b/g, 'Garden')
    .replace(/\bGdns\b/g, 'Gardens');
}

function LayerToggle({ label, on, onClick }: { label: string; on: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className={[
        'rounded-lg px-2 py-1.5 border transition text-left',
        on
          ? 'bg-sky-500/20 border-sky-400/60 text-sky-100'
          : 'bg-slate-800/50 border-slate-700/60 text-slate-400 hover:text-slate-200',
      ].join(' ')}
    >
      <span className="inline-block w-1.5 h-1.5 rounded-full mr-1.5 align-middle"
        style={{ background: on ? '#38bdf8' : '#475569' }} />
      {label}
    </button>
  );
}
