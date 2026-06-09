from __future__ import annotations

import asyncio
import json
import threading
import time
from datetime import datetime, timezone
from typing import Callable

import websocket

from server.config import Settings
from server.discovery import MarketDiscovery
from server.event_bus import EventBus
from server.models import FillEvent, OutcomeSide, ServerEvent


class UserChannelListener:
    def __init__(
        self,
        settings: Settings,
        discovery: MarketDiscovery,
        bus: EventBus,
        on_fill: Callable[[FillEvent], None],
        latency_fn: Callable[[str], int | None],
    ) -> None:
        self._settings = settings
        self._discovery = discovery
        self._bus = bus
        self._on_fill = on_fill
        self._latency_fn = latency_fn
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ws: websocket.WebSocketApp | None = None
        self._condition_id: str | None = None
        self._order_matched: dict[str, float] = {}
        self._confirmed_trades: set[str] = set()

    def start(self, condition_id: str) -> None:
        self._condition_id = condition_id
        self._stop.clear()
        if self._thread and self._thread.is_alive():
            self.reconnect(condition_id)
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass

    def reconnect(self, condition_id: str) -> None:
        self._condition_id = condition_id
        self._order_matched.clear()
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            if not self._condition_id:
                time.sleep(1)
                continue
            url = f"{self._settings.ws_host.rstrip('/')}/ws/user"
            self._ws = websocket.WebSocketApp(
                url,
                on_open=self._on_open,
                on_message=self._on_message,
                on_error=self._on_error,
                on_close=self._on_close,
            )
            self._ws.run_forever(ping_interval=0)
            if not self._stop.is_set():
                time.sleep(2)

    def _on_open(self, ws: websocket.WebSocketApp) -> None:
        sub = {
            "auth": {
                "apiKey": self._settings.clob_api_key,
                "secret": self._settings.clob_secret,
                "passphrase": self._settings.clob_passphrase,
            },
            "type": "user",
            "markets": [self._condition_id],
            "assets_ids": [],
            "initial_dump": True,
        }
        ws.send(json.dumps(sub))
        self._bus.publish_sync({"type": "connection", "data": {"channel": "user", "status": "connected"}})

        def ping_loop() -> None:
            while not self._stop.is_set():
                time.sleep(50)
                try:
                    ws.send("PING")
                except Exception:
                    break

        threading.Thread(target=ping_loop, daemon=True).start()

    def _on_message(self, _ws: websocket.WebSocketApp, message: str) -> None:
        if message in ("PONG", "PING"):
            return
        try:
            payload = json.loads(message)
        except json.JSONDecodeError:
            return
        self._handle_payload(payload)

    def _handle_payload(self, payload: dict) -> None:
        event_type = payload.get("event_type") or payload.get("type", "")
        event_type = str(event_type).lower()

        if event_type == "trade":
            self._handle_trade(payload)
        elif event_type == "order":
            self._handle_order(payload)

    def _handle_trade(self, payload: dict) -> None:
        status = str(payload.get("status", "")).upper()
        trade_id = str(payload.get("id", ""))
        order_id = str(
            payload.get("taker_order_id")
            or payload.get("maker_order_id")
            or payload.get("order_id")
            or ""
        )
        if not order_id:
            maker_orders = payload.get("maker_orders") or []
            if maker_orders:
                order_id = str(maker_orders[0].get("order_id", ""))

        if status == "CONFIRMED" and trade_id:
            if trade_id in self._confirmed_trades:
                return
            self._confirmed_trades.add(trade_id)
            self._bus.publish_sync(
                {
                    "type": "fill_confirmed",
                    "data": {"order_id": order_id, "trade_id": trade_id},
                }
            )
            return

        if status != "MATCHED":
            return

        token_id = str(payload.get("asset_id", ""))
        outcome = self._discovery.outcome_for_token(token_id)
        fill = FillEvent(
            order_id=order_id,
            trade_id=trade_id or None,
            token_id=token_id,
            side=str(payload.get("side", "BUY")).upper(),
            outcome=outcome,
            price=float(payload.get("price", 0)),
            size=float(payload.get("size", 0)),
            status=status,
            matched_at=datetime.now(timezone.utc),
            latency_ms=self._latency_fn(order_id),
            confirmed=False,
        )
        self._on_fill(fill)
        self._bus.publish_sync(ServerEvent.wrap("fill", fill).model_dump(mode="json"))

    def _handle_order(self, payload: dict) -> None:
        update_type = str(payload.get("type", "")).upper()
        if update_type != "UPDATE":
            return
        order_id = str(payload.get("id", ""))
        original = float(payload.get("original_size", 0))
        matched = float(payload.get("size_matched", 0))
        if not order_id or original <= 0:
            return
        prev = self._order_matched.get(order_id, 0)
        if matched <= prev:
            return
        self._order_matched[order_id] = matched
        if matched < original:
            return

        token_id = str(payload.get("asset_id", ""))
        outcome = self._discovery.outcome_for_token(token_id)
        fill = FillEvent(
            order_id=order_id,
            trade_id=None,
            token_id=token_id,
            side=str(payload.get("side", "BUY")).upper(),
            outcome=outcome,
            price=float(payload.get("price", 0)),
            size=matched,
            status="FULL",
            matched_at=datetime.now(timezone.utc),
            latency_ms=self._latency_fn(order_id),
            confirmed=False,
        )
        self._on_fill(fill)
        self._bus.publish_sync(ServerEvent.wrap("fill", fill).model_dump(mode="json"))

    def _on_error(self, _ws: websocket.WebSocketApp, error: Exception) -> None:
        self._bus.publish_sync(
            {"type": "error", "data": {"channel": "user", "message": str(error)}}
        )

    def _on_close(self, _ws: websocket.WebSocketApp, code: int, reason: str) -> None:
        self._bus.publish_sync(
            {
                "type": "connection",
                "data": {"channel": "user", "status": "disconnected", "code": code, "reason": reason},
            }
        )
