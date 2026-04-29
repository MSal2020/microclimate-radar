"""WebSocket fan-out.

The ingestion worker publishes lightweight messages on Redis pub/sub
channels (`nea.readings`, `nea.lightning`, `nea.forecast`). This router
keeps a long-lived subscription and rebroadcasts to all connected
browser clients.
"""
from __future__ import annotations

import asyncio
import json
from contextlib import suppress
from typing import Any

import redis.asyncio as aioredis
import structlog
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

log = structlog.get_logger(__name__)
router = APIRouter()


class Hub:
    """Tracks connected WebSockets and forwards Redis messages."""

    def __init__(self, redis_url: str) -> None:
        self._redis = aioredis.from_url(redis_url, decode_responses=True)
        self._clients: set[WebSocket] = set()
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._pump(), name="ws_pump")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
        await self._redis.aclose()

    async def _pump(self) -> None:
        pubsub = self._redis.pubsub()
        await pubsub.subscribe("nea.readings", "nea.lightning", "nea.forecast", "nea.grid")
        log.info("ws_hub_subscribed")
        try:
            async for msg in pubsub.listen():
                if msg.get("type") != "message":
                    continue
                payload: dict[str, Any] = {
                    "channel": msg["channel"],
                    "data": json.loads(msg["data"]) if msg.get("data") else None,
                }
                await self._broadcast(payload)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.error("ws_pump_crash", err=str(e))

    async def _broadcast(self, payload: dict[str, Any]) -> None:
        if not self._clients:
            return
        dead: list[WebSocket] = []
        for ws in self._clients:
            try:
                await ws.send_json(payload)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)

    def add(self, ws: WebSocket) -> None:
        self._clients.add(ws)

    def remove(self, ws: WebSocket) -> None:
        self._clients.discard(ws)


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    hub: Hub = ws.app.state.ws_hub
    await ws.accept()
    hub.add(ws)
    try:
        # Just keep the connection open; we only push, never expect input.
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.remove(ws)
