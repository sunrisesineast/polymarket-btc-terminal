from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# Polygon mainnet contract addresses (Polymarket docs)
PUSD_ADDRESS = "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB"
CTF_ADDRESS = "0x4D97DCd97eC945f40cF65F87097ACe5EA0476045"
CTF_EXCHANGE = "0xE111180000d2663C0091e4f400237545B87B996B"
NEG_RISK_CTF_EXCHANGE = "0xe2222d279d744050d28e00520010520000310F59"
BTC_SERIES_SLUG = "btc-up-or-down-5m"


@dataclass(frozen=True)
class Settings:
    private_key: str
    builder_api_key: str
    builder_secret: str
    builder_passphrase: str
    clob_api_key: str
    clob_secret: str
    clob_passphrase: str
    deposit_wallet: str
    clob_host: str
    relayer_url: str
    gamma_host: str
    ws_host: str
    chain_id: int
    preset_sizes: list[float]
    slippage_ticks: int
    host: str
    port: int

    @classmethod
    def load(cls) -> Settings:
        preset_raw = os.getenv("PRESET_SIZES", "10,25,50")
        presets = [float(x.strip()) for x in preset_raw.split(",") if x.strip()]
        return cls(
            private_key=os.getenv("PRIVATE_KEY", ""),
            builder_api_key=os.getenv("BUILDER_API_KEY", ""),
            builder_secret=os.getenv("BUILDER_SECRET", ""),
            builder_passphrase=os.getenv("BUILDER_PASS_PHRASE", ""),
            clob_api_key=os.getenv("CLOB_API_KEY", ""),
            clob_secret=os.getenv("CLOB_SECRET", ""),
            clob_passphrase=os.getenv("CLOB_PASS_PHRASE", ""),
            deposit_wallet=os.getenv("DEPOSIT_WALLET", ""),
            clob_host=os.getenv("CLOB_HOST", "https://clob.polymarket.com"),
            relayer_url=os.getenv("RELAYER_URL", "https://relayer-v2.polymarket.com"),
            gamma_host=os.getenv("GAMMA_HOST", "https://gamma-api.polymarket.com"),
            ws_host=os.getenv("WS_HOST", "wss://ws-subscriptions-clob.polymarket.com"),
            chain_id=int(os.getenv("CHAIN_ID", "137")),
            preset_sizes=presets or [10.0, 25.0, 50.0],
            slippage_ticks=int(os.getenv("SLIPPAGE_TICKS", "2")),
            host=os.getenv("HOST", "127.0.0.1"),
            port=int(os.getenv("PORT", "8080")),
        )

    def require_trading(self) -> None:
        missing = []
        for name, val in [
            ("PRIVATE_KEY", self.private_key),
            ("CLOB_API_KEY", self.clob_api_key),
            ("CLOB_SECRET", self.clob_secret),
            ("CLOB_PASS_PHRASE", self.clob_passphrase),
            ("DEPOSIT_WALLET", self.deposit_wallet),
        ]:
            if not val:
                missing.append(name)
        if missing:
            raise RuntimeError(
                f"Missing required env vars: {', '.join(missing)}. Run scripts/onboard.py first."
            )

    def require_onboard(self) -> None:
        missing = []
        for name, val in [
            ("PRIVATE_KEY", self.private_key),
            ("BUILDER_API_KEY", self.builder_api_key),
            ("BUILDER_SECRET", self.builder_secret),
            ("BUILDER_PASS_PHRASE", self.builder_passphrase),
        ]:
            if not val:
                missing.append(name)
        if missing:
            raise RuntimeError(f"Missing required env vars for onboarding: {', '.join(missing)}")
