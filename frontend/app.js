let ws = null;
let selectedSize = 25;
let presetSizes = [10, 25, 50];
let currentOutcome = "UP";
let endTimeMs = null;
let countdownTimer = null;

const els = {
  marketTitle: document.getElementById("market-title"),
  countdown: document.getElementById("countdown"),
  sizeButtons: document.getElementById("size-buttons"),
  chainPreset: document.getElementById("chain-preset"),
  armChain: document.getElementById("arm-chain"),
  btnUp: document.getElementById("btn-up"),
  btnDown: document.getElementById("btn-down"),
  btnSell: document.getElementById("btn-sell"),
  btnCancel: document.getElementById("btn-cancel"),
  fillBody: document.getElementById("fill-body"),
  balance: document.getElementById("balance"),
  openOrders: document.getElementById("open-orders"),
  connUser: document.getElementById("conn-user"),
  connMarket: document.getElementById("conn-market"),
  connHeartbeat: document.getElementById("conn-heartbeat"),
  upBid: document.getElementById("up-bid"),
  upAsk: document.getElementById("up-ask"),
  upLast: document.getElementById("up-last"),
  downBid: document.getElementById("down-bid"),
  downAsk: document.getElementById("down-ask"),
  downLast: document.getElementById("down-last"),
};

function fmtPrice(v) {
  return v == null ? "—" : Number(v).toFixed(2);
}

function fmtTime(iso) {
  const d = new Date(iso);
  return d.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit", fractionalSecondDigits: 3 });
}

function setStatus(el, ok) {
  el.classList.toggle("ok", ok);
  el.classList.toggle("bad", !ok);
}

function renderSizeButtons() {
  els.sizeButtons.innerHTML = "";
  presetSizes.forEach((size) => {
    const btn = document.createElement("button");
    btn.className = "size-btn" + (size === selectedSize ? " active" : "");
    btn.textContent = `$${size}`;
    btn.onclick = () => {
      selectedSize = size;
      renderSizeButtons();
    };
    els.sizeButtons.appendChild(btn);
  });
}

function updateBook(data) {
  els.upBid.textContent = fmtPrice(data.up_bid);
  els.upAsk.textContent = fmtPrice(data.up_ask);
  els.upLast.textContent = fmtPrice(data.up_last);
  els.downBid.textContent = fmtPrice(data.down_bid);
  els.downAsk.textContent = fmtPrice(data.down_ask);
  els.downLast.textContent = fmtPrice(data.down_last);
}

function addFillRow(fill) {
  const tr = document.createElement("tr");
  tr.dataset.orderId = fill.order_id || "";
  tr.className = fill.outcome === "DOWN" ? "row-down" : "row-up";
  tr.innerHTML = `
    <td>${fmtTime(fill.matched_at)}</td>
    <td>${fill.side || "—"}</td>
    <td>${fill.outcome || "—"}</td>
    <td>${fmtPrice(fill.price)}</td>
    <td>${fill.size ?? "—"}</td>
    <td>${fill.latency_ms != null ? fill.latency_ms + " ms" : "—"}</td>
    <td class="status-cell">${fill.status}${fill.confirmed ? ' <span class="confirmed">CONFIRMED</span>' : ""}</td>
  `;
  tr.classList.add("flash");
  els.fillBody.prepend(tr);
  while (els.fillBody.children.length > 100) {
    els.fillBody.removeChild(els.fillBody.lastChild);
  }
}

function markConfirmed(orderId) {
  const rows = els.fillBody.querySelectorAll(`tr[data-order-id="${orderId}"]`);
  rows.forEach((row) => {
    const cell = row.querySelector(".status-cell");
    if (cell && !cell.textContent.includes("CONFIRMED")) {
      cell.innerHTML += ' <span class="confirmed">CONFIRMED</span>';
    }
  });
}

function startCountdown(secondsLeft) {
  if (countdownTimer) clearInterval(countdownTimer);
  let remaining = secondsLeft;
  const tick = () => {
    if (remaining <= 0) {
      els.countdown.textContent = "00:00";
      return;
    }
    const m = Math.floor(remaining / 60);
    const s = remaining % 60;
    els.countdown.textContent = `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
    remaining -= 1;
  };
  tick();
  countdownTimer = setInterval(tick, 1000);
}

async function fetchMarket() {
  try {
    const res = await fetch("/api/market/current");
    if (!res.ok) return;
    const data = await res.json();
    els.marketTitle.textContent = data.window.title;
    endTimeMs = new Date(data.window.end_time).getTime();
    startCountdown(data.seconds_left);
    if (data.book) updateBook(data.book);
  } catch (_) {}
}

async function fetchBalance() {
  try {
    const res = await fetch("/api/balance");
    if (!res.ok) return;
    const data = await res.json();
    els.balance.textContent = Number(data.pusd).toFixed(2);
  } catch (_) {}
}

async function fetchOpenOrders() {
  try {
    const res = await fetch("/api/orders/open");
    if (!res.ok) return;
    const data = await res.json();
    els.openOrders.textContent = (data.orders || []).length;
  } catch (_) {}
}

async function postMarket(side) {
  const chainPreset = els.armChain.checked ? els.chainPreset.value : "none";
  const body = {
    side,
    amount_usdc: selectedSize,
    order_type: "FOK",
    chain_preset: chainPreset,
  };
  const res = await fetch("/api/order/market", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) alert(data.detail || "Order failed");
  fetchOpenOrders();
  fetchBalance();
}

async function sellAll() {
  const res = await fetch("/api/order/sell-all", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ outcome: currentOutcome, order_type: "FAK" }),
  });
  await res.json();
  fetchOpenOrders();
  fetchBalance();
}

async function cancelAll() {
  await fetch("/api/order/cancel-all", { method: "POST" });
  fetchOpenOrders();
}

function connectWs() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.onmessage = (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    const { type, data } = msg;
    switch (type) {
      case "book_update":
        updateBook(data);
        break;
      case "fill":
        addFillRow(data);
        if (data.outcome) currentOutcome = data.outcome;
        fetchOpenOrders();
        fetchBalance();
        break;
      case "fill_confirmed":
        markConfirmed(data.order_id);
        break;
      case "market_rotated":
        els.marketTitle.textContent = data.title;
        endTimeMs = new Date(data.end_time).getTime();
        fetchMarket();
        break;
      case "connection":
        if (data.channel === "user") setStatus(els.connUser, data.status === "connected");
        if (data.channel === "market") setStatus(els.connMarket, data.status === "connected");
        break;
      case "heartbeat_ok":
        setStatus(els.connHeartbeat, true);
        break;
      case "chain_fired":
      case "chain_failed":
        addFillRow({
          matched_at: new Date().toISOString(),
          side: "CHAIN",
          outcome: data.action,
          price: 0,
          size: 0,
          latency_ms: null,
          status: data.status + (data.error ? `: ${data.error}` : ""),
          order_id: data.child_order_id || data.parent_order_id,
        });
        break;
      default:
        break;
    }
  };
  ws.onclose = () => {
    setStatus(els.connUser, false);
    setStatus(els.connMarket, false);
    setTimeout(connectWs, 2000);
  };
}

els.btnUp.onclick = () => postMarket("UP");
els.btnDown.onclick = () => postMarket("DOWN");
els.btnSell.onclick = () => sellAll();
els.btnCancel.onclick = () => cancelAll();

document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
  if (e.key === "u" || e.key === "U") postMarket("UP");
  if (e.key === "d" || e.key === "D") postMarket("DOWN");
  if (e.key === "s" || e.key === "S") sellAll();
  if (e.key === "Escape") cancelAll();
});

async function init() {
  try {
    const cfg = await fetch("/api/config").then((r) => r.json());
    if (cfg.preset_sizes?.length) {
      presetSizes = cfg.preset_sizes;
      selectedSize = presetSizes[1] ?? presetSizes[0];
    }
  } catch (_) {}
  renderSizeButtons();
  connectWs();
  fetchMarket();
  fetchBalance();
  fetchOpenOrders();
  setInterval(fetchMarket, 15000);
  setInterval(fetchBalance, 10000);
  setInterval(fetchOpenOrders, 5000);
}

init();
