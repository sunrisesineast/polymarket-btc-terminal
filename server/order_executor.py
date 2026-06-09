from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from py_clob_client_v2 import (
    AssetType,
    BalanceAllowanceParams,
    MarketOrderArgs,
    OrderType,
    PartialCreateOrderOptions,
    Side,
    SignatureTypeV2,
)

from server.clob import build_trading_client
from server.config import Settings
from server.discovery import MarketDiscovery
from server.models import (
    MarketOrderRequest,
    MarketWindow,
    OrderSubmitResult,
    OrderTypeName,
    OutcomeSide,
    SellAllRequest,
)


class OrderExecutor:
    def __init__(
        self,
        settings: Settings,
        discovery: MarketDiscovery,
    ) -> None:
        self._settings = settings
        self._discovery = discovery
        self._client = build_trading_client(settings)
        self._submit_times: dict[str, float] = {}
        self._order_outcomes: dict[str, OutcomeSide] = {}
        self._order_amounts: dict[str, float] = {}

    @property
    def client(self):
        return self._client

    def record_submit(self, order_id: str, outcome: OutcomeSide | None, amount: float) -> None:
        if not order_id:
            return
        self._submit_times[order_id] = time.time()
        if outcome is not None:
            self._order_outcomes[order_id] = outcome
        self._order_amounts[order_id] = amount

    def latency_ms(self, order_id: str) -> int | None:
        started = self._submit_times.get(order_id)
        if started is None:
            return None
        return int((time.time() - started) * 1000)

    def pop_order_meta(self, order_id: str) -> tuple[OutcomeSide | None, float | None]:
        outcome = self._order_outcomes.pop(order_id, None)
        amount = self._order_amounts.pop(order_id, None)
        self._submit_times.pop(order_id, None)
        return outcome, amount

    def get_order_outcome(self, order_id: str) -> OutcomeSide | None:
        return self._order_outcomes.get(order_id)

    def get_order_amount(self, order_id: str) -> float | None:
        return self._order_amounts.get(order_id)

    def _window(self) -> MarketWindow:
        window = self._discovery.current
        if not window:
            raise RuntimeError("No active BTC 5-min market. Waiting for discovery.")
        return window

    def _tick(self, window: MarketWindow) -> float:
        return float(window.tick_size)

    def _slippage_price(self, token_id: str, side: Side, window: MarketWindow) -> float:
        tick = self._tick(window)
        cushion = self._settings.slippage_ticks * tick
        if side == Side.BUY:
            raw = self._client.get_price(token_id, "BUY")
            best = float(raw.get("price", 0.99))
            return min(0.99, round(best + cushion, 4))
        raw = self._client.get_price(token_id, "SELL")
        best = float(raw.get("price", 0.01))
        return max(0.01, round(best - cushion, 4))

    def _options(self, window: MarketWindow) -> PartialCreateOrderOptions:
        return PartialCreateOrderOptions(
            tick_size=window.tick_size,
            neg_risk=window.neg_risk,
        )

    def _to_order_type(self, name: OrderTypeName) -> OrderType:
        return OrderType[name.value]

    def submit_market_buy(
        self,
        outcome: OutcomeSide,
        amount_usdc: float,
        order_type: OrderTypeName = OrderTypeName.FOK,
    ) -> OrderSubmitResult:
        window = self._window()
        token_id = window.token_for(outcome)
        price = self._slippage_price(token_id, Side.BUY, window)
        ot = self._to_order_type(order_type)
        resp = self._client.create_and_post_market_order(
            order_args=MarketOrderArgs(
                token_id=token_id,
                amount=amount_usdc,
                side=Side.BUY,
                price=price,
                order_type=ot,
            ),
            options=self._options(window),
            order_type=ot,
        )
        order_id = resp.get("orderID") or resp.get("orderId")
        self.record_submit(str(order_id) if order_id else "", outcome, amount_usdc)
        return OrderSubmitResult(
            order_id=str(order_id) if order_id else None,
            status=str(resp.get("status", "unknown")),
            raw=resp if isinstance(resp, dict) else {"response": resp},
        )

    def submit_market_sell_shares(
        self,
        outcome: OutcomeSide,
        shares: float,
        order_type: OrderTypeName = OrderTypeName.FAK,
    ) -> OrderSubmitResult:
        window = self._window()
        token_id = window.token_for(outcome)
        price = self._slippage_price(token_id, Side.SELL, window)
        ot = self._to_order_type(order_type)
        resp = self._client.create_and_post_market_order(
            order_args=MarketOrderArgs(
                token_id=token_id,
                amount=shares,
                side=Side.SELL,
                price=price,
                order_type=ot,
            ),
            options=self._options(window),
            order_type=ot,
        )
        order_id = resp.get("orderID") or resp.get("orderId")
        self.record_submit(str(order_id) if order_id else "", outcome, shares)
        return OrderSubmitResult(
            order_id=str(order_id) if order_id else None,
            status=str(resp.get("status", "unknown")),
            raw=resp if isinstance(resp, dict) else {"response": resp},
        )

    def submit_request(self, req: MarketOrderRequest) -> OrderSubmitResult:
        return self.submit_market_buy(req.side, req.amount_usdc, req.order_type)

    def sell_all(self, req: SellAllRequest) -> OrderSubmitResult:
        window = self._window()
        token_id = window.token_for(req.outcome)
        try:
            bal = self._client.get_balance_allowance(
                BalanceAllowanceParams(
                    asset_type=AssetType.CONDITIONAL,
                    token_id=token_id,
                    signature_type=SignatureTypeV2.POLY_1271,
                )
            )
            shares = float(bal.get("balance", 0)) / 1_000_000
        except Exception:
            shares = 0.0
        if shares <= 0:
            return OrderSubmitResult(order_id=None, status="no_position", raw={"shares": 0})
        return self.submit_market_sell_shares(req.outcome, shares, req.order_type)

    def cancel_all(self) -> dict[str, Any]:
        return self._client.cancel_all()

    def get_open_orders(self) -> list[dict[str, Any]]:
        resp = self._client.get_open_orders()
        if isinstance(resp, list):
            return resp
        if isinstance(resp, dict):
            data = resp.get("data") or resp.get("orders") or []
            return data if isinstance(data, list) else []
        return []

    def now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()
