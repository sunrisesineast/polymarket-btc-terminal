from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class OutcomeSide(str, Enum):
    UP = "UP"
    DOWN = "DOWN"


class OrderTypeName(str, Enum):
    FOK = "FOK"
    FAK = "FAK"
    GTC = "GTC"


class ChainPreset(str, Enum):
    NONE = "none"
    SELL_ALL = "sell_all"
    FLIP = "flip"


class ChainTrigger(str, Enum):
    FULL_FILL = "full_fill"
    ANY_FILL = "any_fill"


class ChainAction(str, Enum):
    SELL_ALL = "SELL_ALL"
    BUY_OPPOSITE = "BUY_OPPOSITE"


class ChainStep(BaseModel):
    trigger: ChainTrigger = ChainTrigger.FULL_FILL
    action: ChainAction
    order_type: OrderTypeName = OrderTypeName.FAK


class MarketWindow(BaseModel):
    event_id: str
    slug: str
    title: str
    condition_id: str
    up_token_id: str
    down_token_id: str
    tick_size: str
    neg_risk: bool
    start_time: datetime
    end_time: datetime

    def token_for(self, side: OutcomeSide) -> str:
        return self.up_token_id if side == OutcomeSide.UP else self.down_token_id

    def opposite(self, side: OutcomeSide) -> OutcomeSide:
        return OutcomeSide.DOWN if side == OutcomeSide.UP else OutcomeSide.UP


class BookSnapshot(BaseModel):
    up_bid: float | None = None
    up_ask: float | None = None
    down_bid: float | None = None
    down_ask: float | None = None
    up_last: float | None = None
    down_last: float | None = None


class FillEvent(BaseModel):
    order_id: str
    trade_id: str | None = None
    token_id: str
    side: Literal["BUY", "SELL"]
    outcome: OutcomeSide | None = None
    price: float
    size: float
    status: str
    matched_at: datetime
    latency_ms: int | None = None
    confirmed: bool = False


class MarketOrderRequest(BaseModel):
    side: OutcomeSide
    amount_usdc: float = Field(gt=0)
    order_type: OrderTypeName = OrderTypeName.FOK
    chain_preset: ChainPreset = ChainPreset.NONE


class SellAllRequest(BaseModel):
    outcome: OutcomeSide
    order_type: OrderTypeName = OrderTypeName.FAK


class OrderSubmitResult(BaseModel):
    order_id: str | None
    status: str
    raw: dict[str, Any] = Field(default_factory=dict)


class ChainFiredEvent(BaseModel):
    parent_order_id: str
    child_order_id: str | None
    action: ChainAction
    status: str
    error: str | None = None


class ServerEvent(BaseModel):
    type: str
    data: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def wrap(cls, event_type: str, payload: BaseModel | dict[str, Any]) -> ServerEvent:
        if isinstance(payload, BaseModel):
            data = payload.model_dump(mode="json")
        else:
            data = payload
        return cls(type=event_type, data=data)
