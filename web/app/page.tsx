'use client';

import dynamic from 'next/dynamic';
import { TopBar } from '@/components/TopBar';
import { TimelineSlider } from '@/components/TimelineSlider';
import { ParksPanel } from '@/components/ParksPanel';

// MapLibre touches `window` on import → must be client-only.
const RadarMap = dynamic(() => import('@/components/RadarMap').then((m) => m.RadarMap), {
  ssr: false,
  loading: () => (
    <div className="absolute inset-0 grid place-items-center bg-slate-950">
      <div className="text-slate-400 text-sm animate-pulse">Loading radar…</div>
    </div>
  ),
});

export default function HomePage() {
  return (
    <main className="relative w-screen h-screen overflow-hidden">
      <RadarMap />
      <TopBar />
      <ParksPanel />
      <TimelineSlider />
    </main>
  );
}
