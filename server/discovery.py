from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx

from server.config import BTC_SERIES_SLUG, Settings
from server.models import MarketWindow, OutcomeSide


def _parse_dt(value: str) -> datetime:
    if value.endswith("Z"):
        value = value.replace("Z", "+00:00")
    return datetime.fromisoformat(value).astimezone(timezone.utc)


class MarketDiscovery:
    def __init__(self, settings: Settings) -> None:
        self._gamma = settings.gamma_host.rstrip("/")
        self._client = httpx.Client(timeout=20.0)
        self._current: MarketWindow | None = None

    @property
    def current(self) -> MarketWindow | None:
        return self._current

    def close(self) -> None:
        self._client.close()

    def fetch_current_window(self) -> MarketWindow | None:
        now = datetime.now(timezone.utc)
        series_resp = self._client.get(
            f"{self._gamma}/series",
            params={"slug": BTC_SERIES_SLUG},
        )
        series_resp.raise_for_status()
        series_list = series_resp.json()
        if not series_list:
            return None

        events = series_list[0].get("events") or []
        candidates: list[tuple[datetime, dict]] = []
        for event in events:
            if not event.get("active") or event.get("closed"):
                continue
            start_raw = event.get("startTime") or event.get("startDate")
            end_raw = event.get("endDate")
            if not start_raw or not end_raw:
                continue
            start = _parse_dt(start_raw)
            end = _parse_dt(end_raw)
            if start <= now < end:
                candidates.append((start, event))
            elif now < start:
                candidates.append((start, event))

        if not candidates:
            return None

        candidates.sort(key=lambda x: x[0])
        for _, event in candidates:
            window = self._load_event_market(event, now)
            if window:
                self._current = window
                return window
        return None

    def _load_event_market(self, event: dict, now: datetime) -> MarketWindow | None:
        slug = event.get("slug")
        if not slug:
            return None
        resp = self._client.get(f"{self._gamma}/events/slug/{slug}")
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        detail = resp.json()
        markets = detail.get("markets") or []
        if not markets:
            return None
        market = markets[0]
        outcomes = json.loads(market.get("outcomes") or "[]")
        token_ids = json.loads(market.get("clobTokenIds") or "[]")
        if len(outcomes) != 2 or len(token_ids) != 2:
            return None

        up_idx = outcomes.index("Up") if "Up" in outcomes else 0
        down_idx = outcomes.index("Down") if "Down" in outcomes else 1

        start_raw = detail.get("startTime") or detail.get("startDate") or event.get("startTime")
        end_raw = detail.get("endDate") or event.get("endDate")
        if not start_raw or not end_raw:
            return None

        start = _parse_dt(start_raw)
        end = _parse_dt(end_raw)
        if now >= end:
            return None

        tick = market.get("orderPriceMinTickSize")
        tick_size = str(tick) if tick is not None else "0.01"

        return MarketWindow(
            event_id=str(detail.get("id") or event.get("id")),
            slug=slug,
            title=detail.get("title") or market.get("question") or slug,
            condition_id=market["conditionId"],
            up_token_id=str(token_ids[up_idx]),
            down_token_id=str(token_ids[down_idx]),
            tick_size=tick_size,
            neg_risk=bool(market.get("negRisk", False)),
            start_time=start,
            end_time=end,
        )

    def outcome_for_token(self, token_id: str) -> OutcomeSide | None:
        if not self._current:
            return None
        if token_id == self._current.up_token_id:
            return OutcomeSide.UP
        if token_id == self._current.down_token_id:
            return OutcomeSide.DOWN
        return None
