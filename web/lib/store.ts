'use client';

import { create } from 'zustand';

export type Activity = 'running' | 'cycling' | 'picnic' | 'kids';

interface AppState {
  // Timeline: minutes from "now"; negative = past, positive = forecast.
  timelineMinutes: number;
  setTimelineMinutes: (m: number) => void;

  playing: boolean;
  togglePlaying: () => void;

  activity: Activity;
  setActivity: (a: Activity) => void;

  // user geolocation
  userLat: number | null;
  userLon: number | null;
  setUserLocation: (lat: number, lon: number) => void;

  // Layer toggles
  showRain: boolean;
  showWind: boolean;
  showLightning: boolean;
  showParks: boolean;
  showStations: boolean;
  toggleLayer: (k: 'showRain' | 'showWind' | 'showLightning' | 'showParks' | 'showStations') => void;
}

export const useApp = create<AppState>((set) => ({
  timelineMinutes: 0,
  setTimelineMinutes: (m) => set({ timelineMinutes: m }),

  playing: false,
  togglePlaying: () => set((s) => ({ playing: !s.playing })),

  activity: 'running',
  setActivity: (a) => set({ activity: a }),

  userLat: null,
  userLon: null,
  setUserLocation: (lat, lon) => set({ userLat: lat, userLon: lon }),

  showRain: true,
  showWind: false,
  showLightning: true,
  showParks: true,
  showStations: false,
  toggleLayer: (k) => set((s) => ({ ...s, [k]: !s[k] })),
}));
