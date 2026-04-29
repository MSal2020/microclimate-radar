'use client';

import { useEffect, useRef } from 'react';

const WS_BASE = process.env.NEXT_PUBLIC_WS_BASE_URL ?? 'ws://localhost:8000';

export interface WsMessage {
  channel: string;
  data: unknown;
}

/**
 * Subscribe to live updates from the API. Reconnects on disconnect with
 * exponential backoff (capped at 30s).
 */
export function useLiveUpdates(onMessage: (msg: WsMessage) => void) {
  const handlerRef = useRef(onMessage);
  handlerRef.current = onMessage;

  useEffect(() => {
    let ws: WebSocket | null = null;
    let attempt = 0;
    let stopped = false;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

    const connect = () => {
      if (stopped) return;
      ws = new WebSocket(`${WS_BASE}/ws`);
      ws.onopen = () => {
        attempt = 0;
      };
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data) as WsMessage;
          handlerRef.current(msg);
        } catch {
          /* ignore malformed */
        }
      };
      ws.onclose = () => {
        if (stopped) return;
        attempt += 1;
        const delay = Math.min(30_000, 500 * 2 ** attempt);
        reconnectTimer = setTimeout(connect, delay);
      };
      ws.onerror = () => {
        ws?.close();
      };
    };
    connect();

    return () => {
      stopped = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, []);
}
