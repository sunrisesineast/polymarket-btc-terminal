from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from server.discovery import MarketDiscovery
from server.event_bus import EventBus
from server.models import (
    ChainAction,
    ChainFiredEvent,
    ChainPreset,
    ChainStep,
    ChainTrigger,
    FillEvent,
    OrderTypeName,
    OutcomeSide,
    ServerEvent,
)
from server.order_executor import OrderExecutor


@dataclass
class PendingChain:
    order_id: str
    outcome: OutcomeSide
    amount_usdc: float
    steps: list[ChainStep] = field(default_factory=list)
    filled_size: float = 0.0


class ChainEngine:
    def __init__(
        self,
        executor: OrderExecutor,
        discovery: MarketDiscovery,
        bus: EventBus,
    ) -> None:
        self._executor = executor
        self._discovery = discovery
        self._bus = bus
        self._pending: dict[str, PendingChain] = {}
        self._lock = asyncio.Lock()

    @staticmethod
    def steps_for_preset(preset: ChainPreset) -> list[ChainStep]:
        if preset == ChainPreset.SELL_ALL:
            return [
                ChainStep(
                    trigger=ChainTrigger.FULL_FILL,
                    action=ChainAction.SELL_ALL,
                    order_type=OrderTypeName.FAK,
                )
            ]
        if preset == ChainPreset.FLIP:
            return [
                ChainStep(
                    trigger=ChainTrigger.FULL_FILL,
                    action=ChainAction.BUY_OPPOSITE,
                    order_type=OrderTypeName.FOK,
                )
            ]
        return []

    def register_order(
        self,
        order_id: str | None,
        outcome: OutcomeSide,
        amount_usdc: float,
        preset: ChainPreset,
    ) -> None:
        if not order_id or preset == ChainPreset.NONE:
            return
        steps = self.steps_for_preset(preset)
        if not steps:
            return
        self._pending[order_id] = PendingChain(
            order_id=order_id,
            outcome=outcome,
            amount_usdc=amount_usdc,
            steps=steps,
        )

    async def on_fill(self, fill: FillEvent) -> None:
        async with self._lock:
            chain = self._pending.pop(fill.order_id, None)
            if not chain or not chain.steps:
                return
            step = chain.steps[0]

        try:
            result = await asyncio.to_thread(self._execute_step_sync, chain, step, fill)
            self._bus.publish_sync(
                ServerEvent.wrap(
                    "chain_fired",
                    ChainFiredEvent(
                        parent_order_id=fill.order_id,
                        child_order_id=result.order_id,
                        action=step.action,
                        status=result.status,
                    ),
                ).model_dump(mode="json")
            )
        except Exception as exc:
            self._bus.publish_sync(
                ServerEvent.wrap(
                    "chain_failed",
                    ChainFiredEvent(
                        parent_order_id=fill.order_id,
                        child_order_id=None,
                        action=step.action,
                        status="failed",
                        error=str(exc),
                    ),
                ).model_dump(mode="json")
            )

    def _execute_step_sync(self, chain: PendingChain, step: ChainStep, fill: FillEvent):
        window = self._discovery.current
        if not window:
            raise RuntimeError("No active market for chain step")

        if step.action == ChainAction.SELL_ALL:
            shares = fill.size
            return self._executor.submit_market_sell_shares(
                chain.outcome,
                shares,
                step.order_type,
            )

        if step.action == ChainAction.BUY_OPPOSITE:
            opposite = window.opposite(chain.outcome)
            return self._executor.submit_market_buy(
                opposite,
                chain.amount_usdc,
                step.order_type,
            )

        raise RuntimeError(f"Unsupported chain action: {step.action}")
