# Polymarket Developer Reference

A practical guide for building trading tools, bots, and custom UIs on Polymarket. Compiled from official docs, SDK exploration, and the BTC 5-min terminal implementation.

**Official docs index:** [https://docs.polymarket.com/llms.txt](https://docs.polymarket.com/llms.txt)

---

## Architecture overview

Polymarket trading is a hybrid system: orders are signed off-chain (EIP-712), matched by a centralized operator (CLOB), and settled on-chain (Polygon).

```
┌─────────────┐     ┌──────────────┐     ┌─────────────────┐
│  Your App   │────▶│  CLOB API    │────▶│  Polygon chain  │
│  (local)    │◀────│  (matching)  │     │  (settlement)   │
└─────────────┘     └──────────────┘     └─────────────────┘
       │                    │
       ▼                    ▼
  Gamma API            WebSockets
  (market discovery)   (live book + fills)
```


| Layer              | Base URL                                               | Auth                         | Use for                                      |
| ------------------ | ------------------------------------------------------ | ---------------------------- | -------------------------------------------- |
| **Gamma API**      | `https://gamma-api.polymarket.com`                     | None                         | Events, markets, series, slugs, token IDs    |
| **CLOB REST**      | `https://clob.polymarket.com`                          | L2 (+ wallet sig for orders) | Place/cancel orders, prices, book, heartbeat |
| **CLOB Market WS** | `wss://ws-subscriptions-clob.polymarket.com/ws/market` | None                         | Live orderbook, prices, trades               |
| **CLOB User WS**   | `wss://ws-subscriptions-clob.polymarket.com/ws/user`   | API key                      | Your orders, fills, trade status             |
| **Relayer**        | `https://relayer-v2.polymarket.com`                    | Builder/Relayer API key      | Gasless wallet deploy, approvals, CTF ops    |
| **Bridge**         | See bridge docs                                        | Varies                       | Deposit/withdraw pUSD cross-chain            |


**Collateral:** All trading uses **pUSD** (not USDC.e). See [pUSD docs](https://docs.polymarket.com/concepts/pusd.md).

**CLOB V2 (April 2026):** V1 SDKs and orders are deprecated on production. Use V2 clients only.

---

## SDKs (recommended)


| Language   | Package                              | Notes                                                                   |
| ---------- | ------------------------------------ | ----------------------------------------------------------------------- |
| TypeScript | `@polymarket/clob-client-v2`         | Full trading + WS examples                                              |
| Python     | `py-clob-client-v2`                  | Trading, POLY_1271 deposit wallet                                       |
| Python     | `py-builder-relayer-client`          | **Use GitHub `main` / `0.0.2rc1+`** — PyPI `0.0.1` lacks deposit wallet |
| TypeScript | `@polymarket/builder-relayer-client` | Gasless on-chain ops                                                    |
| Rust       | `polymarket_client_sdk_v2`           | CLOB only; use TS/Python relayer for wallet deploy                      |


---

## Authentication

Two levels, often used together:

### L1 — Wallet signature

- Proves you control a private key
- Used to **create/derive API credentials** and **sign order payloads**
- EIP-712 `ClobAuthDomain` message

### L2 — API credentials

- `apiKey`, `secret`, `passphrase` (from L1 `createOrDeriveApiKey()`)
- HMAC-SHA256 on REST requests
- Used for: post/cancel orders, balances, heartbeat, User WebSocket

**Rule:** Even with L2 headers, placing orders still requires a **wallet signature** on the order object.

### Signature types and funder

When initializing the client, set `signatureType` + `funderAddress` (where pUSD/tokens live):


| Type          | Value | Who                               | Funder                                     |
| ------------- | ----- | --------------------------------- | ------------------------------------------ |
| EOA           | `0`   | Raw MetaMask                      | Same EOA (needs POL for gas on direct txs) |
| POLY_PROXY    | `1`   | Polymarket.com email/Google login | Proxy wallet                               |
| GNOSIS_SAFE   | `2`   | Older Safe-backed accounts        | Safe address                               |
| **POLY_1271** | `3`   | **New API / deposit wallet**      | Deposit wallet address                     |


**New API projects:** Use **deposit wallet (3)** + relayer for gasless setup.  
**Existing Polymarket.com users:** Match proxy (1) or Safe (2) to the address at [polymarket.com/settings](https://polymarket.com/settings).

**Common mistake:** Signing with MetaMask EOA while funds sit in a proxy — orders fail with balance/signature errors.

---

## Gasless operations (relayer)

Polymarket pays Polygon gas when you route through the relayer:


| Operation                                 | Gasless via relayer?               |
| ----------------------------------------- | ---------------------------------- |
| Deploy deposit wallet                     | Yes                                |
| Token approvals (pUSD, ERC-1155 outcomes) | Yes                                |
| Split / merge / redeem                    | Yes                                |
| **Place/cancel CLOB orders**              | N/A — off-chain signatures, no gas |
| **Trade settlement on match**             | Operator pays — you don't          |


**Relayer auth:** Builder API key from [Settings > API Keys](https://polymarket.com/settings?tab=api-keys). Headers: `RELAYER_API_KEY`, `RELAYER_API_KEY_ADDRESS` (or HMAC builder creds via SDK).

**Deposit wallet flow:**

1. `WALLET-CREATE` via relayer (no user signature in payload)
2. Fund **deposit wallet address** with pUSD (EOA balance does not count)
3. Gasless approval batch via `WALLET` + EIP-712 `DepositWallet` Batch signature
4. `update_balance_allowance` on CLOB with `signature_type=3`
5. Trade with `ClobClient(..., signature_type=POLY_1271, funder=deposit_wallet)`

Docs: [Deposit Wallets](https://docs.polymarket.com/trading/deposit-wallets), [Gasless](https://docs.polymarket.com/trading/gasless)

---

## Market discovery (Gamma API)

No auth required. Three patterns:

1. **By slug** — from URL `polymarket.com/event/{slug}`
2. **By tag** — `GET /tags`, then `?tag_id=`
3. **By series** — recurring markets (e.g. BTC 5-min)

### BTC 5-min Up/Down series

```
GET https://gamma-api.polymarket.com/series?slug=btc-up-or-down-5m
```

Each series contains many **events** (one per 5-min window). For the active window:

1. Filter events where `startTime <= now < endDate`
2. Fetch full detail: `GET /events/slug/{event-slug}`
3. From `markets[0]` extract:


| Field                   | Purpose                                                   |
| ----------------------- | --------------------------------------------------------- |
| `conditionId`           | User WebSocket subscription                               |
| `clobTokenIds`          | JSON array `[Up_token, Down_token]` (match to `outcomes`) |
| `orderPriceMinTickSize` | e.g. `0.01`                                               |
| `negRisk`               | Usually `false` for BTC 5-min                             |
| `endDate` / `startTime` | Countdown / rotation                                      |


**Rotation:** Markets roll every 5 minutes. Poll series or events every ~15s; on rollover, cancel open orders and resubscribe WebSockets with new token/condition IDs.

---

## Order types and execution

All CLOB orders are **limit orders**. "Market" orders = limit with a marketable price.


| Type    | Behavior                                     | Typical use            |
| ------- | -------------------------------------------- | ---------------------- |
| **GTC** | Rests until filled or cancelled              | Maker / limit quotes   |
| **GTD** | Expires at timestamp (+ 60s security buffer) | Time-boxed quotes      |
| **FOK** | Fill entirely now or cancel                  | All-or-nothing entries |
| **FAK** | Fill what's available, cancel rest           | Exits, partial OK      |


**Market order params (Python):**

- **BUY:** `amount` = USDC to spend; `price` = worst-case (slippage cap)
- **SELL:** `amount` = shares to sell; `price` = worst-case bid

**Post-only:** GTC/GTD only; rejected if would cross spread (guaranteed maker).

**Batch:** Up to 15 orders per `post_orders` call.

---

## Fill detection (critical for fast UIs)

The web UI is slow because it polls. Use the **User WebSocket** for sub-second fill awareness.

```
wss://ws-subscriptions-clob.polymarket.com/ws/user
```

Subscribe:

```json
{
  "type": "user",
  "markets": ["0x...condition_id"],
  "auth": { "apiKey": "...", "secret": "...", "passphrase": "..." },
  "initial_dump": true
}
```

Send `"PING"` every ~50s.

### Event timeline


| Event                          | When                     | Use for                                                  |
| ------------------------------ | ------------------------ | -------------------------------------------------------- |
| `trade` status `**MATCHED**`   | ~50–200ms after match    | **Trigger chained orders, UI flash**                     |
| `order` type `**UPDATE`**      | `size_matched` increases | Partial fills; full when `size_matched == original_size` |
| `trade` status `**CONFIRMED**` | ~2–5s, on-chain finality | Settlement badge only                                    |
| `order` `**CANCELLATION**`     | Order cancelled          | UI cleanup                                               |


**Trade status flow:** `MATCHED → MINED → CONFIRMED` (or `RETRYING → FAILED`).

**Security:** User WS credentials must stay **server-side**. Bridge sanitized events to browser clients.

---

## Order chaining (not native)

Polymarket has **no built-in OCO, bracket, or conditional orders**. Build a small engine:

1. Attach optional `chain` steps when submitting order A
2. On User WS `MATCHED` (or full `order` UPDATE), pop chain and submit order B immediately
3. Pre-resolve token IDs, tick size, and slippage price at queue time (not on fill)
4. Use `asyncio.Lock` / threading lock to prevent double-fire from duplicate WS events

**Useful presets:**

- **Sell all on fill** — buy fills → FAK sell matched shares
- **Flip on fill** — buy Up fills → FOK buy Down for same USDC

---

## Heartbeat (required for bots)

If no valid heartbeat within ~10 seconds, **all open orders are cancelled**.

- POST `/heartbeat` every **5 seconds**
- Pass previous `heartbeat_id`; empty string on first call
- Python: `client.post_heartbeat(heartbeat_id)`

---

## Key contract addresses (Polygon mainnet, chain 137)


| Contract                 | Address                                      |
| ------------------------ | -------------------------------------------- |
| CTF Exchange             | `0xE111180000d2663C0091e4f400237545B87B996B` |
| Neg Risk CTF Exchange    | `0xe2222d279d744050d28e00520010520000310F59` |
| Conditional Tokens (CTF) | `0x4D97DCd97eC945f40cF65F87097ACe5EA0476045` |
| pUSD (collateral)        | `0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB` |
| Deposit Wallet Factory   | `0x00000000000Fb5C9ADea0298D729A0CB3823Cc07` |


Full list: [Contracts](https://docs.polymarket.com/resources/contracts)

---

## Recommended app architecture

For any serious trading tool:

```
Browser UI  ←──WebSocket──→  Local Python/Node server  ←──→  Polymarket APIs
(no secrets)                  (PRIVATE_KEY, API creds)
```

- Bind server to `127.0.0.1` only
- `.env` for secrets; never commit
- Persistent User + Market WebSocket connections
- Background heartbeat loop
- Market auto-discovery + rotation for recurring series

This pattern is implemented in `polymarket-btc-terminal` (`server/` + `frontend/`).

---

## Costs: gas vs fees vs spread


| Cost                  | Who pays            | Notes                                    |
| --------------------- | ------------------- | ---------------------------------------- |
| Polygon gas (setup)   | You, unless relayer | Approvals, deploy — use relayer to avoid |
| Polygon gas (trading) | Nobody per order    | Orders are off-chain signatures          |
| Settlement gas        | Polymarket operator | Not your problem                         |
| **Trading fees**      | You                 | Set at match time in CLOB V2             |
| **Spread / slippage** | You                 | Cross the book; use FOK + price cap      |


---

## Pitfalls and debugging


| Symptom                         | Likely cause                                                                                       |
| ------------------------------- | -------------------------------------------------------------------------------------------------- |
| Invalid signature               | Wrong `signatureType` / funder; POLY_1271 needs deposit wallet as maker+signer                     |
| Not enough balance              | pUSD on EOA but trading from deposit wallet; or stale CLOB cache — call `update_balance_allowance` |
| Missing allowance               | Approvals must come **from deposit wallet** via relayer WALLET batch, not EOA `approve()`          |
| FOK rejected                    | Thin book; no full fill at your price cap                                                          |
| All orders cancelled            | Heartbeat stopped or process crashed                                                               |
| Stale token IDs                 | Recurring market rolled; rediscover via Gamma                                                      |
| `get_orders` not found          | Python V2 client uses `get_open_orders()`                                                          |
| Relayer missing deposit methods | Upgrade to `py-builder-relayer-client` from GitHub (`0.0.2rc1+`)                                   |




---

## Quick reference: Python trading client

```python
from py_clob_client_v2 import (
    ApiCreds, ClobClient, MarketOrderArgs, OrderType,
    PartialCreateOrderOptions, Side, SignatureTypeV2,
)

creds = ApiCreds(api_key="...", api_secret="...", api_passphrase="...")
client = ClobClient(
    host="https://clob.polymarket.com",
    chain_id=137,
    key=PRIVATE_KEY,
    creds=creds,
    signature_type=SignatureTypeV2.POLY_1271,
    funder=DEPOSIT_WALLET,
)

# FOK market buy $25 of Up token
resp = client.create_and_post_market_order(
    order_args=MarketOrderArgs(
        token_id=UP_TOKEN,
        amount=25,
        side=Side.BUY,
        price=0.55,  # slippage cap
        order_type=OrderType.FOK,
    ),
    options=PartialCreateOrderOptions(tick_size="0.01", neg_risk=False),
    order_type=OrderType.FOK,
)
```

---

## Project ideas enabled by this stack


| Project                        | Key APIs                                                         |
| ------------------------------ | ---------------------------------------------------------------- |
| Fast recurring-market terminal | Gamma series + User WS + FOK/FAK (see `polymarket-btc-terminal`) |
| Market-making bot              | GTC post-only + Market WS book + heartbeat                       |
| Fill-alerts / Telegram bot     | User WS only                                                     |
| Portfolio dashboard            | Data API positions + Gamma metadata                              |
| Arbitrage scanner              | Multi-market Gamma + CLOB prices/spreads                         |
| Auto-redeem on resolution      | Relayer + CTF redeem after market closes                         |


---

## Links

- [Docs index](https://docs.polymarket.com/llms.txt)
- [Quickstart (trading)](https://docs.polymarket.com/trading/quickstart)
- [Create order](https://docs.polymarket.com/trading/orders/create)
- [User WebSocket](https://docs.polymarket.com/market-data/websocket/user-channel)
- [Order lifecycle](https://docs.polymarket.com/concepts/order-lifecycle)
- [Fetching markets](https://docs.polymarket.com/market-data/fetching-markets)
- [Deposit wallets](https://docs.polymarket.com/trading/deposit-wallets)
- [CLOB V2 migration](https://docs.polymarket.com/v2-migration)

