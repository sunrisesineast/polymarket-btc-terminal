from __future__ import annotations

import json
import threading
import time
from typing import Callable

import websocket

from server.config import Settings
from server.event_bus import EventBus
from server.models import BookSnapshot, ServerEvent


class MarketChannelListener:
    def __init__(
        self,
        settings: Settings,
        bus: EventBus,
        up_token_id: str,
        down_token_id: str,
        on_book: Callable[[BookSnapshot], None] | None = None,
    ) -> None:
        self._settings = settings
        self._bus = bus
        self._up_token = up_token_id
        self._down_token = down_token_id
        self._on_book = on_book
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ws: websocket.WebSocketApp | None = None
        self._book = BookSnapshot()

    @property
    def book(self) -> BookSnapshot:
        return self._book

    def start(self, up_token_id: str, down_token_id: str) -> None:
        self._up_token = up_token_id
        self._down_token = down_token_id
        self._stop.clear()
        if self._thread and self._thread.is_alive():
            self.reconnect(up_token_id, down_token_id)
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

    def reconnect(self, up_token_id: str, down_token_id: str) -> None:
        self._up_token = up_token_id
        self._down_token = down_token_id
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            url = f"{self._settings.ws_host.rstrip('/')}/ws/market"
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
            "type": "market",
            "assets_ids": [self._up_token, self._down_token],
            "markets": [],
            "initial_dump": True,
            "custom_feature_enabled": True,
        }
        ws.send(json.dumps(sub))
        self._bus.publish_sync({"type": "connection", "data": {"channel": "market", "status": "connected"}})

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
        if isinstance(payload, list):
            for item in payload:
                if isinstance(item, dict):
                    self._handle_payload(item)
            return
        if isinstance(payload, dict):
            self._handle_payload(payload)

    def _handle_payload(self, payload: dict) -> None:
        event_type = str(payload.get("event_type", "")).lower()
        asset_id = str(payload.get("asset_id", ""))

        if event_type == "book":
            self._apply_book(asset_id, payload)
        elif event_type == "price_change":
            self._apply_price_change(payload)
        elif event_type == "last_trade_price":
            price = float(payload.get("price", 0))
            if asset_id == self._up_token:
                self._book.up_last = price
            elif asset_id == self._down_token:
                self._book.down_last = price
            self._emit_book()

    def _apply_book(self, asset_id: str, payload: dict) -> None:
        bids = payload.get("bids") or []
        asks = payload.get("asks") or []
        best_bid = float(bids[0]["price"]) if bids else None
        best_ask = float(asks[0]["price"]) if asks else None
        if asset_id == self._up_token:
            self._book.up_bid = best_bid
            self._book.up_ask = best_ask
        elif asset_id == self._down_token:
            self._book.down_bid = best_bid
            self._book.down_ask = best_ask
        self._emit_book()

    def _apply_price_change(self, payload: dict) -> None:
        changes = payload.get("price_changes") or payload.get("changes") or []
        for change in changes:
            asset_id = str(change.get("asset_id", ""))
            best_bid = change.get("best_bid")
            best_ask = change.get("best_ask")
            if asset_id == self._up_token:
                if best_bid is not None:
                    self._book.up_bid = float(best_bid)
                if best_ask is not None:
                    self._book.up_ask = float(best_ask)
            elif asset_id == self._down_token:
                if best_bid is not None:
                    self._book.down_bid = float(best_bid)
                if best_ask is not None:
                    self._book.down_ask = float(best_ask)
        self._emit_book()

    def _emit_book(self) -> None:
        if self._on_book:
            self._on_book(self._book)
        self._bus.publish_sync(ServerEvent.wrap("book_update", self._book).model_dump(mode="json"))

    def _on_error(self, _ws: websocket.WebSocketApp, error: Exception) -> None:
        self._bus.publish_sync(
            {"type": "error", "data": {"channel": "market", "message": str(error)}}
        )

    def _on_close(self, _ws: websocket.WebSocketApp, code: int, reason: str) -> None:
        self._bus.publish_sync(
            {
                "type": "connection",
                "data": {"channel": "market", "status": "disconnected", "code": code, "reason": reason},
            }
        )
