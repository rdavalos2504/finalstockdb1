/* script.js — Stock Price Research frontend logic */

const API = "";   // same origin — FastAPI serves both

// ── Utility ───────────────────────────────────────────────────────────────────
function show(el, cls = "") {
  el.classList.remove("hidden", "success", "error");
  if (cls) el.classList.add(cls);
}
function hide(el) { el.classList.add("hidden"); }

function setResult(el, text, type = "") {
  el.textContent = text;
  show(el, type);
}

function fmt(num, decimals = 2) {
  if (num === null || num === undefined) return "—";
  return Number(num).toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function fmtVol(n) {
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(1) + "M";
  if (n >= 1_000)     return (n / 1_000).toFixed(0) + "K";
  return String(n);
}

// ── Fetch & Store ─────────────────────────────────────────────────────────────
async function fetchStocks() {
  const raw   = document.getElementById("fetchTickers").value.trim();
  const start = document.getElementById("fetchStart").value;
  const btn   = document.getElementById("fetchBtn");
  const result= document.getElementById("fetchResult");

  if (!raw) { setResult(result, "Please enter at least one ticker.", "error"); return; }

  const tickers = raw.split(",").map(t => t.trim().toUpperCase()).filter(Boolean);
  btn.innerHTML = '<span class="loader"></span> Fetching…';
  btn.disabled  = true;
  setResult(result, "Downloading data from Yahoo Finance…");

  try {
    const resp = await fetch(`${API}/stocks/fetch`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tickers, start_date: start }),
    });
    const data = await resp.json();

    if (!resp.ok) throw new Error(data.detail || "Fetch failed");

    const lines = Object.entries(data.fetch_results).map(([sym, res]) => {
      if (res.status === "ok")
        return `✅ ${sym}: ${res.rows_inserted} new rows inserted`;
      return `⚠️  ${sym}: ${res.status} — ${res.reason || ""}`;
    });
    setResult(result, lines.join("\n"), "success");

    // Refresh ticker list
    loadTickers();

  } catch (err) {
    setResult(result, "Error: " + err.message, "error");
  } finally {
    btn.innerHTML = "Fetch & Store";
    btn.disabled  = false;
  }
}

// ── Load Ticker List ──────────────────────────────────────────────────────────
async function loadTickers() {
  const container = document.getElementById("tickerList");
  container.innerHTML = '<span style="color:#888;font-size:0.85rem">Loading…</span>';

  try {
    const resp = await fetch(`${API}/stocks`);
    const data = await resp.json();

    if (!data.tickers || data.tickers.length === 0) {
      container.innerHTML =
        '<span style="color:#888;font-size:0.85rem">No tickers yet — fetch some above.</span>';
      return;
    }

    container.innerHTML = "";
    data.tickers.forEach(ticker => {
      const tag = document.createElement("span");
      tag.className   = "tag";
      tag.textContent = ticker;
      tag.title       = `Click to load ${ticker}`;
      tag.onclick     = () => {
        document.getElementById("historyTicker").value = ticker;
        document.getElementById("summaryTicker").value = ticker;
        loadHistory();
        loadSummary();
        document.getElementById("historyTable")
                .scrollIntoView({ behavior: "smooth" });
      };
      container.appendChild(tag);
    });

  } catch (err) {
    container.innerHTML =
      `<span style="color:var(--red);font-size:0.85rem">Failed to load tickers: ${err.message}</span>`;
  }
}

// ── Load Price History ────────────────────────────────────────────────────────
async function loadHistory() {
  const ticker = document.getElementById("historyTicker").value.trim().toUpperCase();
  const limit  = document.getElementById("historyLimit").value || 30;
  const result = document.getElementById("historyResult");
  const table  = document.getElementById("historyTable");
  const body   = document.getElementById("historyBody");

  if (!ticker) { setResult(result, "Please enter a ticker symbol.", "error"); return; }

  hide(table);
  setResult(result, "Loading…");

  try {
    const resp = await fetch(`${API}/stocks/${ticker}?limit=${limit}`);
    const data = await resp.json();

    if (!resp.ok) throw new Error(data.detail || "Not found");

    hide(result);
    body.innerHTML = "";

    // Sort ascending by date for display
    const sorted = [...data].sort((a, b) => a.date.localeCompare(b.date));

    sorted.forEach((row, i) => {
      const prev  = i > 0 ? sorted[i - 1].close : row.close;
      const up    = row.close >= prev;
      const tr    = document.createElement("tr");
      tr.innerHTML = `
        <td>${row.date}</td>
        <td>$${fmt(row.open)}</td>
        <td>$${fmt(row.high)}</td>
        <td>$${fmt(row.low)}</td>
        <td class="${up ? "up" : "down"}">$${fmt(row.close)}</td>
        <td>${fmtVol(row.volume)}</td>
      `;
      body.appendChild(tr);
    });

    show(table);

  } catch (err) {
    setResult(result, "Error: " + err.message, "error");
    hide(table);
  }
}

// ── Load Summary Stats ────────────────────────────────────────────────────────
async function loadSummary() {
  const ticker = document.getElementById("summaryTicker").value.trim().toUpperCase();
  const result = document.getElementById("summaryResult");
  const cards  = document.getElementById("summaryCards");

  if (!ticker) { setResult(result, "Please enter a ticker symbol.", "error"); return; }

  hide(cards);
  setResult(result, "Loading summary…");

  try {
    const resp = await fetch(`${API}/stocks/${ticker}/summary`);
    const d    = await resp.json();

    if (!resp.ok) throw new Error(d.detail || "Not found");

    hide(result);

    const stats = [
      { label: "Ticker",        value: d.ticker },
      { label: "Latest Close",  value: `$${fmt(d.latest_close)}` },
      { label: "52-Week High",  value: `$${fmt(d.high_52w)}` },
      { label: "52-Week Low",   value: `$${fmt(d.low_52w)}` },
      { label: "Avg Volume",    value: fmtVol(d.avg_volume) },
      { label: "Total Bars",    value: d.total_bars.toLocaleString() },
      { label: "First Date",    value: d.first_date },
      { label: "Last Date",     value: d.last_date },
    ];

    cards.innerHTML = stats.map(s => `
      <div class="stat-card">
        <div class="label">${s.label}</div>
        <div class="value">${s.value}</div>
      </div>
    `).join("");

    show(cards);

  } catch (err) {
    setResult(result, "Error: " + err.message, "error");
    hide(cards);
  }
}

// ── Keyboard shortcuts ────────────────────────────────────────────────────────
document.addEventListener("keydown", e => {
  if (e.key === "Enter") {
    const active = document.activeElement;
    if (active.id === "fetchTickers" || active.id === "fetchStart") fetchStocks();
    if (active.id === "historyTicker" || active.id === "historyLimit") loadHistory();
    if (active.id === "summaryTicker") loadSummary();
  }
});
