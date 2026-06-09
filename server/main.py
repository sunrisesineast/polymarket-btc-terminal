from __future__ import annotations

import asyncio
import contextlib
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from server.chain_engine import ChainEngine
from server.clob import build_trading_client, get_collateral_balance
from server.config import Settings
from server.discovery import MarketDiscovery
from server.event_bus import EventBus
from server.heartbeat import HeartbeatLoop
from server.models import FillEvent, MarketOrderRequest, SellAllRequest, ServerEvent
from server.order_executor import OrderExecutor
from server.ws_market import MarketChannelListener
from server.ws_user import UserChannelListener

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"


class AppState:
    def __init__(self) -> None:
        self.settings = Settings.load()
        self.bus = EventBus()
        self.discovery = MarketDiscovery(self.settings)
        self.executor: OrderExecutor | None = None
        self.chain: ChainEngine | None = None
        self.user_ws: UserChannelListener | None = None
        self.market_ws: MarketChannelListener | None = None
        self.heartbeat: HeartbeatLoop | None = None
        self._rotation_task: asyncio.Task | None = None
        self._pump_task: asyncio.Task | None = None
        self._heartbeat_task: asyncio.Task | None = None
        self._current_condition: str | None = None

    def _ensure_trading(self) -> None:
        self.settings.require_trading()
        if self.executor is None:
            self.executor = OrderExecutor(self.settings, self.discovery)
            self.chain = ChainEngine(self.executor, self.discovery, self.bus)

    def _on_fill_sync(self, fill: FillEvent) -> None:
        if self.chain is None:
            return
        loop = self.bus._loop
        if loop is None:
            return
        asyncio.run_coroutine_threadsafe(self.chain.on_fill(fill), loop)

    def _apply_market(self, window) -> None:
        if self._current_condition == window.condition_id:
            return
        self._current_condition = window.condition_id
        if self.executor:
            with contextlib.suppress(Exception):
                self.executor.cancel_all()
        if self.user_ws:
            self.user_ws.reconnect(window.condition_id)
        else:
            self.user_ws = UserChannelListener(
                self.settings,
                self.discovery,
                self.bus,
                on_fill=self._on_fill_sync,
                latency_fn=lambda oid: self.executor.latency_ms(oid) if self.executor else None,
            )
            self.user_ws.start(window.condition_id)
        if self.market_ws:
            self.market_ws.reconnect(window.up_token_id, window.down_token_id)
        else:
            self.market_ws = MarketChannelListener(
                self.settings,
                self.bus,
                window.up_token_id,
                window.down_token_id,
            )
            self.market_ws.start(window.up_token_id, window.down_token_id)
        self.bus.publish_sync(
            ServerEvent.wrap(
                "market_rotated",
                {
                    "title": window.title,
                    "slug": window.slug,
                    "condition_id": window.condition_id,
                    "end_time": window.end_time.isoformat(),
                    "start_time": window.start_time.isoformat(),
                },
            ).model_dump(mode="json")
        )

    async def rotation_loop(self) -> None:
        while True:
            try:
                window = await asyncio.to_thread(self.discovery.fetch_current_window)
                if window:
                    self._apply_market(window)
            except Exception as exc:
                self.bus.publish_sync({"type": "error", "data": {"channel": "discovery", "message": str(exc)}})
            await asyncio.sleep(15)


state = AppState()


@asynccontextmanager
async def lifespan(app: FastAPI):
    loop = asyncio.get_running_loop()
    state.bus.bind_loop(loop)
    state._pump_task = asyncio.create_task(state.bus.run_pump())

    try:
        state.settings.require_trading()
        state._ensure_trading()
        state.heartbeat = HeartbeatLoop(state.settings, state.bus)
        state._heartbeat_task = asyncio.create_task(state.heartbeat.run_async())
        state._rotation_task = asyncio.create_task(state.rotation_loop())
    except RuntimeError as exc:
        state.bus.publish_sync({"type": "error", "data": {"channel": "startup", "message": str(exc)}})

    yield

    if state._rotation_task:
        state._rotation_task.cancel()
    if state._heartbeat_task:
        state._heartbeat_task.cancel()
    if state._pump_task:
        state._pump_task.cancel()
    if state.user_ws:
        state.user_ws.stop()
    if state.market_ws:
        state.market_ws.stop()
    state.discovery.close()


app = FastAPI(title="Polymarket BTC Terminal", lifespan=lifespan)

if FRONTEND.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND)), name="static")


@app.get("/")
async def index():
    index_path = FRONTEND / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend not found")
    return FileResponse(index_path)


@app.get("/api/config")
async def get_config() -> dict[str, Any]:
    return {
        "preset_sizes": state.settings.preset_sizes,
        "deposit_wallet": state.settings.deposit_wallet or None,
    }


@app.get("/api/market/current")
async def get_current_market() -> dict[str, Any]:
    window = state.discovery.current
    if not window:
        window = await asyncio.to_thread(state.discovery.fetch_current_window)
    if not window:
        raise HTTPException(status_code=404, detail="No active BTC 5-min market")
    book = state.market_ws.book if state.market_ws else None
    now = datetime.now(timezone.utc)
    seconds_left = max(0, int((window.end_time - now).total_seconds()))
    return {
        "window": window.model_dump(mode="json"),
        "book": book.model_dump(mode="json") if book else {},
        "seconds_left": seconds_left,
    }


@app.get("/api/orders/open")
async def get_open_orders() -> dict[str, Any]:
    state._ensure_trading()
    assert state.executor is not None
    orders = await asyncio.to_thread(state.executor.get_open_orders)
    return {"orders": orders}


@app.get("/api/balance")
async def get_balance() -> dict[str, Any]:
    state._ensure_trading()
    client = build_trading_client(state.settings)
    balance = await asyncio.to_thread(get_collateral_balance, client)
    return {"pusd": balance}


@app.post("/api/order/market")
async def post_market_order(req: MarketOrderRequest) -> dict[str, Any]:
    state._ensure_trading()
    assert state.executor is not None and state.chain is not None
    result = await asyncio.to_thread(state.executor.submit_request, req)
    if result.order_id and req.chain_preset.value != "none":
        state.chain.register_order(result.order_id, req.side, req.amount_usdc, req.chain_preset)
    return result.model_dump(mode="json")


@app.post("/api/order/sell-all")
async def post_sell_all(req: SellAllRequest) -> dict[str, Any]:
    state._ensure_trading()
    assert state.executor is not None
    result = await asyncio.to_thread(state.executor.sell_all, req)
    return result.model_dump(mode="json")


@app.post("/api/order/cancel-all")
async def post_cancel_all() -> dict[str, Any]:
    state._ensure_trading()
    assert state.executor is not None
    result = await asyncio.to_thread(state.executor.cancel_all)
    return {"result": result}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await state.bus.register(ws)
    try:
        while True:
            await ws.receive_text()
    except Exception:
        pass
    finally:
        state.bus.unregister(ws)


def run() -> None:
    import uvicorn

    settings = Settings.load()
    uvicorn.run(
        "server.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
    )


if __name__ == "__main__":
    run()
