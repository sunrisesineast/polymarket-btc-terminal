# Polymarket BTC 5-Min Trading Terminal

Local trading terminal for Polymarket Bitcoin Up/Down 5-minute markets. Uses a gasless deposit wallet (POLY_1271), real-time fill detection via the User WebSocket, and optional order chains that fire immediately on fill.

## Prerequisites

- Python 3.11+
- Polymarket Builder/Relayer API key ([Settings > API Keys](https://polymarket.com/settings?tab=api-keys))
- A fresh EOA private key to own the deposit wallet (keep separate from main funds)

## Setup

```bash
cd polymarket-btc-terminal
python -m venv .venv
.venv\Scripts\activate   # Windows
pip install -e .

copy .env.example .env
# Edit .env with PRIVATE_KEY and BUILDER_* credentials

python scripts/onboard.py
# Fund the printed DEPOSIT_WALLET with pUSD via Polymarket bridge
```

## Run

```bash
uvicorn server.main:app --host 127.0.0.1 --port 8080
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080)

## Hotkeys

| Key | Action |
|-----|--------|
| `U` | FOK buy Up at selected size |
| `D` | FOK buy Down at selected size |
| `S` | FAK sell all (current position) |
| `Esc` | Cancel all open orders |

## Chain presets

- **None** — single order only
- **Sell all on fill** — after buy fills, FAK sell matched shares
- **Flip on fill** — after buy fills, FOK buy opposite side for same USDC

## Security

- Server binds to `127.0.0.1` only
- Never commit `.env` or expose API keys in the browser
- Credentials stay on the local Python server
