'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import maplibregl, { Map as MlMap, NavigationControl, GeolocateControl } from 'maplibre-gl';
import { useQuery } from '@tanstack/react-query';
import { MapboxOverlay } from '@deck.gl/mapbox';
import { BitmapLayer } from '@deck.gl/layers';
import { api, type Park, type Station, type LightningStrike } from '@/lib/api';
import { useApp } from '@/lib/store';
import { useLiveUpdates } from '@/lib/ws';
import { pickFrame, useRainFrames } from '@/lib/rainFrames';

const ONEMAP_TILE =
  process.env.NEXT_PUBLIC_ONEMAP_TILE_URL ??
  'https://www.onemap.gov.sg/maps/tiles/Default/{z}/{x}/{y}.png';

const SG_CENTER: [number, number] = [103.8198, 1.3521];
const SG_BOUNDS: [[number, number], [number, number]] = [
  [103.6, 1.2],
  [104.1, 1.5],
];

const VERDICT_COLOR: Record<Park['verdict'], string> = {
  go: '#16a34a',
  ok: '#84cc16',
  risky: '#f59e0b',
  avoid: '#ef4444',
};

export function RadarMap() {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<MlMap | null>(null);
  const overlayRef = useRef<MapboxOverlay | null>(null);
  const [ready, setReady] = useState(false);

  const { showStations, showParks, showLightning, showRain, activity, userLat, userLon, timelineMinutes } = useApp();
  const { frames: rainFrames } = useRainFrames();

  const stationsQ = useQuery({ queryKey: ['stations'], queryFn: () => api.stations(), refetchInterval: 60_000 });
  const lightningQ = useQuery({
    queryKey: ['lightning'],
    queryFn: () => api.lightning(30),
    refetchInterval: 30_000,
  });
  const parksQ = useQuery({
    queryKey: ['parks', activity, userLat, userLon],
    queryFn: () =>
      api.parks({
        activity,
        lat: userLat ?? undefined,
        lon: userLon ?? undefined,
        limit: 80,
      }),
    refetchInterval: 60_000,
  });

  // Refetch on WS pings (rain frames refetched via React Query interval; we
  // could invalidate them too, but useRainFrames already rebuilds on data
  // change so the auto-refetch is enough for now).
  useLiveUpdates((msg) => {
    if (msg.channel === 'nea.readings') {
      stationsQ.refetch();
      parksQ.refetch();
    } else if (msg.channel === 'nea.lightning') {
      lightningQ.refetch();
    } else if (msg.channel === 'nea.forecast') {
      parksQ.refetch();
    }
  });

  // -------- Map init --------
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = new maplibregl.Map({
      container: containerRef.current,
      style: {
        version: 8,
        sources: {
          onemap: {
            type: 'raster',
            tiles: [ONEMAP_TILE],
            tileSize: 256,
            attribution:
              '<a href="https://www.onemap.gov.sg/" target="_blank">OneMap</a> &copy; SLA',
          },
        },
        layers: [{ id: 'onemap-tiles', type: 'raster', source: 'onemap' }],
      },
      center: SG_CENTER,
      zoom: 11.2,
      maxBounds: SG_BOUNDS,
      attributionControl: { compact: true },
    });
    map.addControl(new NavigationControl({ visualizePitch: false }), 'top-right');
    map.addControl(
      new GeolocateControl({
        positionOptions: { enableHighAccuracy: true },
        trackUserLocation: true,
      }),
      'top-right',
    );
    map.on('load', () => {
      // Empty sources up-front; we hydrate them from React Query.
      map.addSource('parks', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
      map.addLayer({
        id: 'parks-pins',
        type: 'circle',
        source: 'parks',
        paint: {
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, 5, 14, 10],
          'circle-color': ['get', 'color'],
          'circle-stroke-width': 2,
          'circle-stroke-color': '#0b1220',
          'circle-opacity': 0.95,
        },
      });
      map.addLayer({
        id: 'parks-labels',
        type: 'symbol',
        source: 'parks',
        minzoom: 13,
        layout: {
          'text-field': ['get', 'name'],
          'text-size': 11,
          'text-offset': [0, 1.2],
          'text-anchor': 'top',
        },
        paint: {
          'text-color': '#f8fafc',
          'text-halo-color': '#0b1220',
          'text-halo-width': 1.5,
        },
      });

      map.addSource('stations', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
      map.addLayer({
        id: 'stations-dots',
        type: 'circle',
        source: 'stations',
        paint: {
          'circle-radius': 3,
          'circle-color': '#60a5fa',
          'circle-stroke-color': '#0b1220',
          'circle-stroke-width': 1,
          'circle-opacity': 0.85,
        },
      });

      map.addSource('lightning', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
      map.addLayer({
        id: 'lightning-glow',
        type: 'circle',
        source: 'lightning',
        paint: {
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 9, 6, 14, 18],
          'circle-color': '#facc15',
          'circle-blur': 0.7,
          'circle-opacity': 0.55,
        },
      });
      map.addLayer({
        id: 'lightning-core',
        type: 'circle',
        source: 'lightning',
        paint: {
          'circle-radius': 3,
          'circle-color': '#fde68a',
          'circle-stroke-color': '#a16207',
          'circle-stroke-width': 1,
        },
      });

      // deck.gl overlay (for the rain BitmapLayer). Sits on top of MapLibre layers.
      const overlay = new MapboxOverlay({ interleaved: false, layers: [] });
      // MapLibre v4 supports addControl for IControls. MapboxOverlay implements that interface.
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      map.addControl(overlay as any);
      overlayRef.current = overlay;

      setReady(true);
    });
    mapRef.current = map;
    return () => {
      overlayRef.current = null;
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // -------- Rain layer (timeline-driven) --------
  useEffect(() => {
    const overlay = overlayRef.current;
    if (!overlay || !ready) return;
    if (!showRain || rainFrames.length === 0) {
      overlay.setProps({ layers: [] });
      return;
    }
    const frame = pickFrame(rainFrames, timelineMinutes);
    if (!frame) {
      overlay.setProps({ layers: [] });
      return;
    }
    const [west, south, east, north] = frame.bounds;
    const rainLayer = new BitmapLayer({
      id: 'rain',
      image: frame.canvas,
      bounds: [west, south, east, north],
      opacity: 0.85,
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      pickable: false as any,
    });
    overlay.setProps({ layers: [rainLayer] });
  }, [ready, showRain, rainFrames, timelineMinutes]);

  // -------- Park pins --------
  const parksGeo = useMemo(() => parksToGeoJSON(parksQ.data ?? []), [parksQ.data]);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const src = map.getSource('parks') as maplibregl.GeoJSONSource | undefined;
    src?.setData(parksGeo);
    map.setLayoutProperty('parks-pins', 'visibility', showParks ? 'visible' : 'none');
    map.setLayoutProperty('parks-labels', 'visibility', showParks ? 'visible' : 'none');
  }, [parksGeo, showParks, ready]);

  // -------- Stations --------
  const stationsGeo = useMemo(() => stationsToGeoJSON(stationsQ.data ?? []), [stationsQ.data]);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const src = map.getSource('stations') as maplibregl.GeoJSONSource | undefined;
    src?.setData(stationsGeo);
    map.setLayoutProperty('stations-dots', 'visibility', showStations ? 'visible' : 'none');
  }, [stationsGeo, showStations, ready]);

  // -------- Lightning --------
  const lightningGeo = useMemo(() => lightningToGeoJSON(lightningQ.data ?? []), [lightningQ.data]);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const src = map.getSource('lightning') as maplibregl.GeoJSONSource | undefined;
    src?.setData(lightningGeo);
    map.setLayoutProperty('lightning-glow', 'visibility', showLightning ? 'visible' : 'none');
    map.setLayoutProperty('lightning-core', 'visibility', showLightning ? 'visible' : 'none');
  }, [lightningGeo, showLightning, ready]);

  return <div ref={containerRef} className="absolute inset-0" />;
}

// ---------- helpers ----------
function parksToGeoJSON(parks: Park[]): GeoJSON.FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: parks.map((p) => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [p.lon, p.lat] },
      properties: {
        id: p.id,
        name: p.name,
        score: p.score,
        verdict: p.verdict,
        color: VERDICT_COLOR[p.verdict],
      },
    })),
  };
}

function stationsToGeoJSON(stations: Station[]): GeoJSON.FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: stations.map((s) => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
      properties: { id: s.id, name: s.name },
    })),
  };
}

function lightningToGeoJSON(strikes: LightningStrike[]): GeoJSON.FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: strikes.map((s, i) => ({
      type: 'Feature',
      id: i,
      geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
      properties: { ts: s.ts, type: s.type ?? 'unknown' },
    })),
  };
}
