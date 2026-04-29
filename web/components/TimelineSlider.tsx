'use client';

import { useEffect } from 'react';
import { Pause, Play, RotateCcw } from 'lucide-react';
import { useApp } from '@/lib/store';

const MIN = -60;
const MAX = 120;
const STEP = 5;

export function TimelineSlider() {
  const { timelineMinutes, setTimelineMinutes, playing, togglePlaying } = useApp();

  // Auto-advance when playing.
  useEffect(() => {
    if (!playing) return;
    const id = setInterval(() => {
      const next = timelineMinutes + STEP;
      if (next > MAX) {
        setTimelineMinutes(MIN);
      } else {
        setTimelineMinutes(next);
      }
    }, 350);
    return () => clearInterval(id);
  }, [playing, timelineMinutes, setTimelineMinutes]);

  const pct = ((timelineMinutes - MIN) / (MAX - MIN)) * 100;
  const label = formatLabel(timelineMinutes);

  return (
    <footer className="absolute bottom-4 left-4 right-4 z-20">
      <div className="glass rounded-2xl px-4 py-3 shadow-lg">
        <div className="flex items-center gap-3">
          <button
            onClick={togglePlaying}
            className="w-9 h-9 rounded-full bg-sky-500 hover:bg-sky-400 transition flex items-center justify-center shadow"
            aria-label={playing ? 'Pause' : 'Play'}
          >
            {playing ? <Pause className="w-4 h-4 text-white" /> : <Play className="w-4 h-4 text-white ml-0.5" />}
          </button>
          <button
            onClick={() => setTimelineMinutes(0)}
            className="w-9 h-9 rounded-full bg-slate-700 hover:bg-slate-600 transition flex items-center justify-center"
            aria-label="Reset to now"
            title="Reset to now"
          >
            <RotateCcw className="w-4 h-4 text-slate-100" />
          </button>

          <div className="flex-1">
            <div className="flex justify-between text-[11px] text-slate-400 mb-1">
              <span>−1 h</span>
              <span className="text-slate-200 font-semibold tabular-nums">{label}</span>
              <span>+2 h</span>
            </div>
            <div className="relative h-2 rounded-full bg-slate-700/70 overflow-hidden">
              <div
                className="absolute left-0 top-0 h-full bg-gradient-to-r from-sky-500 to-indigo-500"
                style={{ width: `${pct}%` }}
              />
              <div
                className="absolute top-1/2 -translate-y-1/2 w-3 h-3 rounded-full bg-white shadow ring-2 ring-sky-500"
                style={{ left: `calc(${pct}% - 6px)` }}
              />
              {/* "Now" tick */}
              <div
                className="absolute top-0 h-full w-px bg-white/50"
                style={{ left: `${((0 - MIN) / (MAX - MIN)) * 100}%` }}
              />
            </div>
            <input
              type="range"
              className="absolute inset-x-0 opacity-0 cursor-pointer h-2"
              min={MIN}
              max={MAX}
              step={STEP}
              value={timelineMinutes}
              onChange={(e) => setTimelineMinutes(Number(e.target.value))}
              aria-label="Time"
            />
          </div>
        </div>
      </div>
    </footer>
  );
}

function formatLabel(m: number): string {
  if (m === 0) return 'Now';
  const sign = m > 0 ? '+' : '−';
  const abs = Math.abs(m);
  if (abs >= 60) {
    const h = Math.floor(abs / 60);
    const r = abs % 60;
    return r === 0 ? `${sign}${h} h` : `${sign}${h} h ${r} min`;
  }
  return `${sign}${abs} min`;
}
