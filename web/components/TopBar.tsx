'use client';

import { useQuery } from '@tanstack/react-query';
import { Activity, AlertTriangle, Cloud, CloudRain, Droplets, Thermometer, Wind } from 'lucide-react';
import { api } from '@/lib/api';

const ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  air_temperature: Thermometer,
  rainfall: CloudRain,
  relative_humidity: Droplets,
  wind_speed: Wind,
  wind_direction: Wind,
};

const UNITS: Record<string, string> = {
  air_temperature: '°C',
  rainfall: 'mm',
  relative_humidity: '%',
  wind_speed: 'kt',
  wind_direction: '°',
};

const LABELS: Record<string, string> = {
  air_temperature: 'Temp',
  rainfall: 'Rain',
  relative_humidity: 'Humidity',
  wind_speed: 'Wind',
  wind_direction: 'Wind dir',
};

export function TopBar() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['now'],
    queryFn: () => api.now(),
    refetchInterval: 60_000,
  });

  return (
    <header className="absolute top-0 left-0 right-0 z-20 px-4 pt-4">
      <div className="glass rounded-2xl px-4 py-3 flex items-center gap-3 shadow-lg">
        <div className="flex items-center gap-2 mr-2">
          <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-sky-400 to-indigo-600 flex items-center justify-center shadow">
            <Cloud className="w-5 h-5 text-white" />
          </div>
          <div>
            <div className="text-sm font-semibold leading-tight">Microclimate Radar</div>
            <div className="text-[11px] text-slate-400 leading-tight">Singapore · live NEA</div>
          </div>
        </div>

        <div className="flex-1 flex flex-wrap items-center gap-3 justify-end">
          {isLoading && <span className="text-xs text-slate-400">Loading…</span>}
          {isError && (
            <span className="text-xs text-amber-warn flex items-center gap-1">
              <AlertTriangle className="w-3 h-3" /> data unavailable
            </span>
          )}
          {data &&
            Object.entries(data.variables).map(([k, v]) => {
              const Icon = ICONS[k] ?? Activity;
              return (
                <div key={k} className="flex items-center gap-1.5 text-sm">
                  <Icon className="w-4 h-4 text-slate-300" />
                  <span className="text-slate-400">{LABELS[k] ?? k}</span>
                  <span className="font-semibold tabular-nums">
                    {v.avg !== null ? v.avg.toFixed(1) : '—'}
                    <span className="text-slate-400 ml-0.5 text-xs">{UNITS[k] ?? ''}</span>
                  </span>
                </div>
              );
            })}
        </div>
      </div>
    </header>
  );
}
