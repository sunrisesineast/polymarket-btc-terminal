from __future__ import annotations

import asyncio
import threading
import time

from server.clob import build_trading_client
from server.config import Settings
from server.event_bus import EventBus


class HeartbeatLoop:
    def __init__(self, settings: Settings, bus: EventBus) -> None:
        self._settings = settings
        self._bus = bus
        self._client = build_trading_client(settings)
        self._heartbeat_id = ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop.clear()
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                resp = self._client.post_heartbeat(self._heartbeat_id)
                if isinstance(resp, dict):
                    self._heartbeat_id = resp.get("heartbeat_id") or resp.get("heartbeatId") or self._heartbeat_id
                self._bus.publish_sync({"type": "heartbeat_ok", "data": {"ok": True}})
            except Exception as exc:
                self._bus.publish_sync(
                    {"type": "error", "data": {"channel": "heartbeat", "message": str(exc)}}
                )
            time.sleep(5)

    async def run_async(self) -> None:
        """Alternative asyncio-based heartbeat for use inside FastAPI lifespan."""
        while True:
            try:
                resp = await asyncio.to_thread(self._client.post_heartbeat, self._heartbeat_id)
                if isinstance(resp, dict):
                    self._heartbeat_id = resp.get("heartbeat_id") or resp.get("heartbeatId") or self._heartbeat_id
                self._bus.publish_sync({"type": "heartbeat_ok", "data": {"ok": True}})
            except Exception as exc:
                self._bus.publish_sync(
                    {"type": "error", "data": {"channel": "heartbeat", "message": str(exc)}}
                )
            await asyncio.sleep(5)
