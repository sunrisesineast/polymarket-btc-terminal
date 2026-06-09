#!/usr/bin/env python3
"""One-time onboarding: deploy deposit wallet, gasless approvals, derive CLOB API keys."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.clob import build_trading_client, derive_and_save_credentials, sync_balances
from server.config import Settings
from server.relayer import (
    deploy_deposit_wallet_if_needed,
    build_relayer,
    get_deposit_wallet_address,
    submit_trading_approvals,
)


def _upsert_env(path: Path, updates: dict[str, str]) -> None:
    lines: list[str] = []
    if path.exists():
        lines = path.read_text(encoding="utf-8").splitlines()
    keys_written = set()
    new_lines: list[str] = []
    for line in lines:
        if not line or line.strip().startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key, _, _ = line.partition("=")
        key = key.strip()
        if key in updates:
            new_lines.append(f"{key}={updates[key]}")
            keys_written.add(key)
        else:
            new_lines.append(line)
    for key, value in updates.items():
        if key not in keys_written:
            new_lines.append(f"{key}={value}")
    path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def main() -> None:
    settings = Settings.load()
    settings.require_onboard()

    env_path = ROOT / ".env"
    if not env_path.exists():
        example = ROOT / ".env.example"
        if example.exists():
            env_path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            env_path.write_text("", encoding="utf-8")

    print("=== Polymarket BTC Terminal — Onboarding ===\n")

    relayer = build_relayer(settings)
    deposit_wallet = get_deposit_wallet_address(relayer)
    print(f"Deposit wallet (deterministic): {deposit_wallet}")

    deploy_deposit_wallet_if_needed(relayer)
    submit_trading_approvals(relayer, deposit_wallet)

    print("\nDeriving CLOB API credentials...")
    creds = derive_and_save_credentials(settings)

    updates = {
        "DEPOSIT_WALLET": deposit_wallet,
        "CLOB_API_KEY": creds.api_key,
        "CLOB_SECRET": creds.api_secret,
        "CLOB_PASS_PHRASE": creds.api_passphrase,
    }
    _upsert_env(env_path, updates)
    print(f"Saved credentials to {env_path}")

    settings = Settings.load()
    client = build_trading_client(settings)
    print("Syncing CLOB balance cache...")
    sync_balances(client)
    print("\n=== Onboarding complete ===")
    print(f"\nFund this address with pUSD: {deposit_wallet}")
    print("Use Polymarket bridge: https://docs.polymarket.com/trading/bridge/deposit")
    print("\nThen run: uvicorn server.main:app --host 127.0.0.1 --port 8080")


if __name__ == "__main__":
    main()
