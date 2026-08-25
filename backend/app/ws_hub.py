"""WebSocket hub: broadcasts live updates (status changes, chat, stats) to connected frontend clients."""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import WebSocket

from app.logger import log


class WSHub:
    """Simple pub/sub hub for WebSocket clients."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._clients.add(ws)
        log.info("WS client connected (%d total)", len(self._clients))

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.discard(ws)
        log.info("WS client disconnected (%d total)", len(self._clients))

    async def broadcast(self, event_type: str, payload: dict[str, Any]) -> None:
        """Send a typed event to all connected clients."""
        if not self._clients:
            return
        message = json.dumps({"type": event_type, "payload": payload}, ensure_ascii=False, default=str)
        dead: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_text(message)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._clients.discard(ws)

    async def send_to(self, ws: WebSocket, event_type: str, payload: dict[str, Any]) -> None:
        message = json.dumps({"type": event_type, "payload": payload}, ensure_ascii=False, default=str)
        await ws.send_text(message)


# Singleton
hub = WSHub()