const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));
const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 });

let state = null;
let quotes = {};
let selectedRisk = "medium";
let selectedHorizon = "short";
let selectedStrategy = "balanced";
let selectedSymbol = "SPY";
let selectedRange = "1d";
let selectedInterval = "1m";
let autoTimer = null;
let liveTimer = null;
let liveEnabled = true;
let marketInFlight = false;
let chartStore = {};
let configDirty = false;
let configSaveTimer = null;
let configSaving = false;
let backtest = null;
let backtestRunning = false;

async function api(path, options = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), options.timeout || 14000);
  try {
    const response = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      ...options,
    });
    if (!response.ok) {
      const detail = await response.json().catch(() => ({}));
      throw new Error(detail.detail || `Request failed: ${response.status}`);
    }
    return response.json();
  } finally {
    clearTimeout(timer);
  }
}

function setStatus(message) {
  const status = $("#status");
  if (status) status.textContent = message;
}

function formatDate(value) {
  if (!value) return "Never";
  return new Date(value).toLocaleString();
}

function formatTime(value) {
  if (!value) return "-";
  return new Date(value).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" });
}

function cssMove(value) {
  return Number(value || 0) >= 0 ? "green" : "red";
}

function setBusy(isBusy) {
  ["#runAgent", "#runDry", "#saveConfig", "#resetAgent", "#runBacktest"].forEach((id) => {
    const button = $(id);
    if (button) button.disabled = isBusy;
  });
}

function latestHistoryPoint() {
  const history = state?.equity_history || [];
  return history.length ? history[history.length - 1] : null;
}

async function loadState() {
  state = await api("/api/state");
  selectedSymbol = state.config.watchlist?.[0] || selectedSymbol;
  render();
}

function buildConfigPayload() {
  return {
    watchlist: $("#watchlist").value
      .split(/[,\n]/)
      .map((symbol) => symbol.trim().toUpperCase())
      .filter(Boolean),
    risk_level: selectedRisk,
    trading_horizon: selectedHorizon,
    strategy_preset: selectedStrategy,
    max_positions: Number($("#maxPositions").value || 8),
    starting_cash: Number($("#startingCash").value || 100000),
    min_trade_value: Number($("#minTrade").value || 250),
    allow_fractional: $("#fractional").checked,
    auto_trade_enabled: $("#autoTrade").checked,
  };
}

function scheduleConfigSave() {
  configDirty = true;
  if (configSaveTimer) clearTimeout(configSaveTimer);
  configSaveTimer = setTimeout(() => {
    saveConfig({ silent: true }).catch((error) => setStatus(error.message));
  }, 250);
}

async function saveConfig(options = {}) {
  const { silent = false } = options;
  configSaving = true;
  const payload = {
    ...buildConfigPayload(),
  };
  try {
    state = await api("/api/config", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    configDirty = false;
    configSaving = false;
    if (!payload.watchlist.includes(selectedSymbol)) {
      selectedSymbol = payload.watchlist[0] || "SPY";
    }
    if (!silent) setStatus("Config saved.");
    render();
  } finally {
    configSaving = false;
  }
}

async function runAgent(dryRun = false) {
  setBusy(true);
  try {
    await saveConfig();
    state = await api("/api/agent/run", {
      method: "POST",
      body: JSON.stringify({ dry_run: dryRun }),
      timeout: 25000,
    });
    setStatus(dryRun ? "Dry run complete. No orders were saved." : "Agent cycle complete.");
    render();
    await refreshMarket(true);
  } catch (error) {
    setStatus(error.name === "AbortError" ? "Agent request timed out." : error.message);
  } finally {
    setBusy(false);
  }
}

async function runBacktest() {
  setBusy(true);
  backtestRunning = true;
  $("#backtestStatus").textContent = "Running";
  setStatus("Backtest running against historical prices...");
  renderBacktest();
  try {
    await saveConfig({ silent: true });
    backtest = await api("/api/agent/backtest?range=1y", { timeout: 45000 });
    $("#backtestStatus").textContent = `Validated ${backtest.summary?.symbols || 0} symbols`;
    setStatus("Backtest complete. Review return, drawdown, Sharpe, win rate, and turnover before trusting a setup.");
    renderBacktest();
  } catch (error) {
    $("#backtestStatus").textContent = "Failed";
    setStatus(error.name === "AbortError" ? "Backtest timed out. Try fewer symbols." : error.message);
  } finally {
    backtestRunning = false;
    setBusy(false);
  }
}

async function resetAgent() {
  if (!confirm("Reset the paper account, positions, orders, and equity history?")) return;
  setBusy(true);
  try {
    state = await api("/api/agent/reset", { method: "POST" });
    setStatus("Paper account reset.");
    render();
    await refreshMarket(true);
  } catch (error) {
    setStatus(error.message);
  } finally {
    setBusy(false);
  }
}

async function refreshMarket(force = false) {
  if (!state || (marketInFlight && !force)) return;
  marketInFlight = true;
  $("#liveStatus").textContent = "Refreshing";
  try {
    const snapshot = await api("/api/market/snapshot", { timeout: 12000 });
    quotes = snapshot.quotes || {};
    state = snapshot.state || state;
    $("#liveStatus").textContent = `Live - ${formatTime(snapshot.timestamp)}`;
    $("#marketUpdated").textContent = `Updated ${formatTime(snapshot.timestamp)}`;
    setStatus(Object.keys(snapshot.errors || {}).length ? "Some symbols could not update." : "Live market data refreshed.");
    render();
    if ($("#view-markets").classList.contains("active")) {
      loadSymbolChart(selectedSymbol);
    }
  } catch (error) {
    $("#liveStatus").textContent = "Feed delayed";
    setStatus(error.name === "AbortError" ? "Market refresh timed out. The UI is still usable." : error.message);
  } finally {
    marketInFlight = false;
  }
}

async function loadSymbolChart(symbol) {
  if (!symbol) return;
  $("#selectedSymbol").textContent = symbol;
  try {
    const result = await api(
      `/api/market/history/${encodeURIComponent(symbol)}?range=${selectedRange}&interval=${selectedInterval}`,
      { timeout: 12000 },
    );
    drawAdvancedChart("symbol", $("#symbolChart"), result.bars || [], {
      stroke: "#234e70",
      fill: "rgba(35, 78, 112, 0.12)",
      empty: "No intraday bars available for this range.",
      valueFormatter: (value) => money.format(value),
    });
  } catch {
    drawAdvancedChart("symbol", $("#symbolChart"), [], {
      stroke: "#234e70",
      fill: "rgba(35, 78, 112, 0.12)",
      empty: "Chart data unavailable.",
      valueFormatter: (value) => money.format(value),
    });
  }
}

function startLive() {
  if (liveTimer) clearInterval(liveTimer);
  liveEnabled = true;
  $("#liveToggle").textContent = "Live On";
  $("#liveToggle").classList.add("primary");
  $("#liveToggle").classList.remove("secondary");
  refreshMarket(true);
  liveTimer = setInterval(() => refreshMarket(false), 3000);
}

function stopLive() {
  liveEnabled = false;
  $("#liveToggle").textContent = "Live Off";
  $("#liveToggle").classList.remove("primary");
  $("#liveToggle").classList.add("secondary");
  if (liveTimer) clearInterval(liveTimer);
  liveTimer = null;
  $("#liveStatus").textContent = "Paused";
}

function agentIntervalMs() {
  return 30000;
}

function agentIntervalLabel() {
  return "30s";
}

function switchView(view) {
  $$(".tabs [data-view]").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === view);
  });
  $$(".view").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `view-${view}`);
  });
  if (view === "markets") {
    setTimeout(() => loadSymbolChart(selectedSymbol), 0);
  }
  if (view === "overview") {
    setTimeout(drawEquityChart, 0);
  }
}

async function openMarketSymbol(symbol) {
  selectedSymbol = symbol;
  switchView("markets");
  render();
  await loadSymbolChart(selectedSymbol);
}

function render() {
  if (!state) return;
  const config = state.config;
  if (!configDirty && !configSaving) {
    selectedRisk = config.risk_level;
    selectedHorizon = config.trading_horizon || "short";
    selectedStrategy = config.strategy_preset || "balanced";
  }

  $("#equity").textContent = money.format(state.equity || state.initial_cash || 0);
  $("#cash").textContent = money.format(state.cash || 0);
  $("#pnl").textContent = money.format(state.total_pnl || 0);
  $("#pnl").className = cssMove(state.total_pnl || 0);
  $("#realizedPnl").textContent = money.format(state.realized_pnl || 0);
  $("#realizedPnl").className = cssMove(state.realized_pnl || 0);
  $("#unrealizedPnl").textContent = money.format(state.unrealized_pnl || 0);
  $("#unrealizedPnl").className = cssMove(state.unrealized_pnl || 0);
  $("#lastRun").textContent = formatDate(latestHistoryPoint()?.timestamp || state.last_run);

  if (!configDirty && !configSaving) {
    $("#watchlist").value = (config.watchlist || []).join(", ");
    $("#startingCash").value = config.starting_cash;
    $("#minTrade").value = config.min_trade_value;
    $("#maxPositions").value = config.max_positions || 8;
    $("#autoTrade").checked = config.auto_trade_enabled;
    $("#fractional").checked = config.allow_fractional;
  }

  $$("[data-risk]").forEach((button) => {
    button.classList.toggle("active", button.dataset.risk === selectedRisk);
  });
  $$("[data-horizon]").forEach((button) => {
    button.classList.toggle("active", button.dataset.horizon === selectedHorizon);
  });
  $$("[data-strategy]").forEach((button) => {
    button.classList.toggle("active", button.dataset.strategy === selectedStrategy);
  });

  renderWatchlist();
  renderSelectedQuote();
  renderMarketRows();
  renderPositions();
  renderOrders();
  renderProfitLedger();
  renderDecisions();
  renderBacktest();
  drawEquityChart();
}

function renderWatchlist() {
  const symbols = state.config.watchlist || [];
  const wrap = $("#watchlistGrid");
  if (!symbols.length) {
    wrap.innerHTML = `<div class="empty">Add symbols to the watchlist.</div>`;
    return;
  }
  wrap.innerHTML = symbols
    .map((symbol) => {
      const quote = quotes[symbol];
      const active = symbol === selectedSymbol ? "active" : "";
      const change = quote?.change_percent || 0;
      return `
        <button type="button" class="ticker-card ${active}" data-symbol="${symbol}">
          <span>${symbol}</span>
          <strong>${quote ? money.format(quote.price) : "--"}</strong>
          <em class="${cssMove(change)}">${quote ? `${change.toFixed(2)}%` : "pending"}</em>
        </button>`;
    })
    .join("");
}

function renderSelectedQuote() {
  const quote = quotes[selectedSymbol];
  $("#selectedSymbol").textContent = selectedSymbol;
  $("#selectedProvider").textContent = quote?.provider || "Provider pending";
  $("#selectedPrice").textContent = quote ? money.format(quote.price) : "$0.00";
  $("#selectedChange").textContent = quote ? `${quote.change_percent.toFixed(2)}%` : "0.00%";
  $("#selectedChange").className = cssMove(quote?.change_percent || 0);
  const providerNames = [...new Set(Object.values(quotes).map((item) => item.provider).filter(Boolean))];
  $("#providerStatus").textContent = providerNames.length ? providerNames.join(", ") : "Providers pending";
}

function renderMarketRows() {
  const symbols = state.config.watchlist || [];
  const tbody = $("#marketRows");
  if (!symbols.length) {
    tbody.innerHTML = `<tr><td class="empty" colspan="6">No symbols configured.</td></tr>`;
    return;
  }
  tbody.innerHTML = symbols
    .map((symbol) => {
      const quote = quotes[symbol];
      if (!quote) {
        return `<tr data-symbol="${symbol}"><td>${symbol}</td><td colspan="5" class="empty">Waiting for quote.</td></tr>`;
      }
      return `
        <tr data-symbol="${symbol}">
          <td>${symbol}</td>
          <td>${money.format(quote.price)}</td>
          <td class="${cssMove(quote.change_percent)}">${quote.change_percent.toFixed(2)}%</td>
          <td>${quote.previous_close ? money.format(quote.previous_close) : "-"}</td>
          <td>${quote.provider}</td>
          <td>${formatTime(quote.timestamp)}</td>
        </tr>`;
    })
    .join("");
}

function renderPositions() {
  const positions = Object.values(state.positions || {});
  $("#positionCount").textContent = `${positions.length} open`;
  const tbody = $("#positions");
  if (!positions.length) {
    tbody.innerHTML = `<tr><td class="empty" colspan="7">No open positions.</td></tr>`;
    return;
  }
  tbody.innerHTML = positions
    .map(
      (position) => `
      <tr data-position-symbol="${position.symbol}" class="position-row">
        <td>${position.symbol}</td>
        <td>${number.format(position.qty)}</td>
        <td>${money.format(position.avg_cost)}</td>
        <td>${money.format(position.market_price || 0)}</td>
        <td>${money.format(position.market_value || 0)}</td>
        <td class="${cssMove(position.unrealized_pnl || 0)}">${money.format(position.unrealized_pnl || 0)}</td>
        <td>${((position.weight || 0) * 100).toFixed(2)}%</td>
      </tr>`,
    )
    .join("");
}

function renderOrders() {
  const orders = state.orders || [];
  $("#orderCount").textContent = `${orders.length} filled`;
  const tbody = $("#orders");
  if (!orders.length) {
    tbody.innerHTML = `<tr><td class="empty" colspan="7">No orders yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = orders
    .slice(0, 40)
    .map(
      (order) => `
      <tr>
        <td>${new Date(order.timestamp).toLocaleTimeString()}</td>
        <td class="${order.side === "buy" ? "green" : "red"}">${order.side.toUpperCase()}</td>
        <td>${order.symbol}</td>
        <td>${number.format(order.qty)}</td>
        <td>${money.format(order.price)}</td>
        <td>${money.format(order.notional)}</td>
        <td class="${cssMove(order.realized_pnl || 0)}">${money.format(order.realized_pnl || 0)}</td>
      </tr>`,
    )
    .join("");
}

function renderProfitLedger() {
  const realized = state.realized_pnl || 0;
  const unrealized = state.unrealized_pnl || 0;
  $("#accountRealized").textContent = money.format(realized);
  $("#accountUnrealized").textContent = money.format(unrealized);
  $("#accountTotal").textContent = money.format(state.total_pnl || 0);
  $("#accountRealized").className = cssMove(realized);
  $("#accountUnrealized").className = cssMove(unrealized);
  $("#accountTotal").className = cssMove(state.total_pnl || 0);

  const entries = Object.entries(state.realized_by_symbol || {}).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
  $("#realizedSummary").textContent = entries.length ? `${entries.length} realized symbols` : "No realized trades";
  const wrap = $("#profitLedger");
  if (!entries.length) {
    wrap.innerHTML = `<div class="empty">Sell a paper position to lock in realized profit or loss.</div>`;
    return;
  }
  wrap.innerHTML = entries
    .map(
      ([symbol, value]) => `
      <div class="ledger-row">
        <span>${symbol}</span>
        <strong class="${cssMove(value)}">${money.format(value)}</strong>
      </div>`,
    )
    .join("");
}

function renderDecisions() {
  const decisions = state.decisions || [];
  $("#decisionCount").textContent = `${decisions.length} signals`;
  const wrap = $("#decisions");
  if (!decisions.length) {
    wrap.innerHTML = `<div class="empty">Run the agent to generate decisions.</div>`;
    return;
  }
  wrap.innerHTML = decisions
    .map((decision) => {
      const action = (decision.action || "hold").toLowerCase();
      const signals = decision.signals || [];
      const regime = decision.regime?.label || "Regime pending";
      return `
        <article class="decision">
          <div class="decision-head">
            <div class="symbol-line">
              <span class="symbol">${decision.symbol}</span>
              <span class="badge ${action}">${action}</span>
              <span class="confidence">${money.format(decision.quote?.price || 0)} - target ${(decision.target_weight * 100).toFixed(2)}%</span>
            </div>
            <span class="confidence">${decision.agent_settings?.horizon || ""} / ${decision.agent_settings?.strategy || ""} / ${regime} / ${(decision.confidence * 100).toFixed(1)}%</span>
          </div>
          <p class="reason">${decision.reason}</p>
          <div class="signal-grid">
            ${signals
              .map(
                (signal) => `
                <div class="signal">
                  <strong>${signal.name} - ${(signal.score * 100).toFixed(0)}%</strong>
                  ${signal.detail}
                </div>`,
              )
              .join("")}
          </div>
        </article>`;
    })
    .join("");
}

function renderBacktest() {
  const summaryWrap = $("#backtestSummary");
  const rows = $("#backtestRows");
  if (!summaryWrap || !rows) return;
  if (backtestRunning) {
    summaryWrap.innerHTML = `<div class="empty">Testing current agent settings across the watchlist...</div>`;
    rows.innerHTML = `<tr><td class="empty" colspan="8">Backtest in progress.</td></tr>`;
    return;
  }
  if (!backtest) {
    summaryWrap.innerHTML = `<div class="empty">Run a backtest before trusting a new risk, style, or algorithm setup.</div>`;
    rows.innerHTML = `<tr><td class="empty" colspan="8">No validation results yet.</td></tr>`;
    return;
  }
  const summary = backtest.summary || {};
  summaryWrap.innerHTML = `
    <div><span>Avg Return</span><strong class="${cssMove(summary.average_return)}">${((summary.average_return || 0) * 100).toFixed(2)}%</strong></div>
    <div><span>Avg Sharpe</span><strong class="${cssMove(summary.average_sharpe)}">${Number(summary.average_sharpe || 0).toFixed(2)}</strong></div>
    <div><span>Avg Win Rate</span><strong>${((summary.average_win_rate || 0) * 100).toFixed(1)}%</strong></div>
    <div><span>Worst Drawdown</span><strong class="red">${((summary.worst_drawdown || 0) * 100).toFixed(2)}%</strong></div>
    <div><span>Top Ranked</span><strong>${(summary.best_symbols || []).join(", ") || "-"}</strong></div>
    <div><span>Walk-Forward Passes</span><strong>${summary.walk_forward_passes || 0}</strong></div>
  `;
  const results = backtest.symbols || [];
  if (!results.length) {
    rows.innerHTML = `<tr><td class="empty" colspan="8">No symbols returned validation data.</td></tr>`;
    return;
  }
  rows.innerHTML = results
    .map((result) => {
      const metrics = result.metrics || {};
      const totalReturn = metrics.total_return || 0;
      const drawdown = metrics.max_drawdown || 0;
      return `
        <tr>
          <td>${result.symbol}</td>
          <td>${result.regime?.label || result.status}</td>
          <td class="${cssMove(totalReturn)}">${(totalReturn * 100).toFixed(2)}%</td>
          <td>${((metrics.win_rate || 0) * 100).toFixed(1)}%</td>
          <td class="${cssMove(metrics.sharpe || 0)}">${Number(metrics.sharpe || 0).toFixed(2)}</td>
          <td class="${cssMove(drawdown)}">${(drawdown * 100).toFixed(2)}%</td>
          <td>${metrics.trades || 0}</td>
          <td>${Number(metrics.turnover || 0).toFixed(2)}x</td>
        </tr>`;
    })
    .join("");
}

function drawEquityChart() {
  const data = (state.equity_history || []).map((point) => ({
    timestamp: point.timestamp,
    close: point.equity,
  }));
  drawAdvancedChart("equity", $("#equityChart"), data, {
    stroke: "#0f766e",
    fill: "rgba(15, 118, 110, 0.14)",
    empty: "Equity history appears after live ticks or agent cycles.",
    valueFormatter: (value) => money.format(value),
  });
}

function resizeCanvas(canvas) {
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const width = Math.max(300, Math.floor(rect.width * dpr));
  const height = Math.max(180, Math.floor(rect.height * dpr));
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  return { width, height, dpr };
}

function drawAdvancedChart(key, canvas, bars, options) {
  if (!canvas) return;
  const { width, height, dpr } = resizeCanvas(canvas);
  const ctx = canvas.getContext("2d");
  const pad = {
    left: 72 * dpr,
    right: 76 * dpr,
    top: 24 * dpr,
    bottom: 42 * dpr,
  };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  const points = bars
    .map((bar) => ({ time: bar.timestamp, value: Number(bar.close) }))
    .filter((point) => Number.isFinite(point.value));

  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#fbf7ee";
  ctx.fillRect(0, 0, width, height);

  ctx.strokeStyle = "#e2dccf";
  ctx.lineWidth = 1 * dpr;
  ctx.fillStyle = "#65706d";
  ctx.font = `${12 * dpr}px system-ui`;
  ctx.textBaseline = "middle";

  for (let i = 0; i <= 4; i += 1) {
    const y = pad.top + (plotH / 4) * i;
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(width - pad.right, y);
    ctx.stroke();
  }

  if (points.length < 2) {
    ctx.fillStyle = "#65706d";
    ctx.font = `${15 * dpr}px system-ui`;
    ctx.fillText(options.empty, pad.left, pad.top + 22 * dpr);
    chartStore[key] = { points: [], rawBars: bars, canvas, options };
    return;
  }

  const values = points.map((point) => point.value);
  const rawMin = Math.min(...values);
  const rawMax = Math.max(...values);
  const padding = Math.max((rawMax - rawMin) * 0.08, rawMax * 0.0005, 0.01);
  const min = rawMin - padding;
  const max = rawMax + padding;
  const spread = max - min;
  const xFor = (index) => pad.left + (index / (points.length - 1)) * plotW;
  const yFor = (value) => pad.top + (1 - (value - min) / spread) * plotH;

  ctx.fillStyle = "#65706d";
  ctx.textAlign = "right";
  for (let i = 0; i <= 4; i += 1) {
    const value = max - (spread / 4) * i;
    const y = pad.top + (plotH / 4) * i;
    ctx.fillText(options.valueFormatter(value), pad.left - 10 * dpr, y);
  }

  const labelIndexes = [0, Math.floor(points.length / 2), points.length - 1];
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  labelIndexes.forEach((index) => {
    const point = points[index];
    const label = new Date(point.time).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    ctx.fillText(label, xFor(index), height - pad.bottom + 14 * dpr);
  });

  ctx.beginPath();
  points.forEach((point, index) => {
    const x = xFor(index);
    const y = yFor(point.value);
    if (index === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = options.stroke;
  ctx.lineWidth = 2.4 * dpr;
  ctx.stroke();

  const gradient = ctx.createLinearGradient(0, pad.top, 0, height - pad.bottom);
  gradient.addColorStop(0, options.fill);
  gradient.addColorStop(1, "rgba(255, 255, 255, 0)");
  ctx.lineTo(width - pad.right, height - pad.bottom);
  ctx.lineTo(pad.left, height - pad.bottom);
  ctx.closePath();
  ctx.fillStyle = gradient;
  ctx.fill();

  const last = points[points.length - 1];
  const lastX = xFor(points.length - 1);
  const lastY = yFor(last.value);
  ctx.beginPath();
  ctx.arc(lastX, lastY, 4.5 * dpr, 0, Math.PI * 2);
  ctx.fillStyle = options.stroke;
  ctx.fill();
  ctx.strokeStyle = options.stroke;
  ctx.setLineDash([4 * dpr, 4 * dpr]);
  ctx.beginPath();
  ctx.moveTo(pad.left, lastY);
  ctx.lineTo(width - pad.right, lastY);
  ctx.stroke();
  ctx.setLineDash([]);

  const priceText = options.valueFormatter(last.value);
  ctx.font = `${12 * dpr}px system-ui`;
  const badgeW = ctx.measureText(priceText).width + 16 * dpr;
  const badgeH = 24 * dpr;
  ctx.fillStyle = options.stroke;
  ctx.fillRect(width - pad.right + 8 * dpr, lastY - badgeH / 2, badgeW, badgeH);
  ctx.fillStyle = "#fff";
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillText(priceText, width - pad.right + 16 * dpr, lastY);

  chartStore[key] = { points, rawBars: bars, canvas, options, pad, plotW, plotH, min, max, dpr };
}

function updateTooltip(key, event) {
  let chart = chartStore[key];
  const tooltip = $(`#${key}Tooltip`);
  if (!chart || !chart.points.length || !tooltip) return;
  drawAdvancedChart(key, chart.canvas, chart.rawBars, chart.options);
  chart = chartStore[key];
  const rect = chart.canvas.getBoundingClientRect();
  const x = (event.clientX - rect.left) * chart.dpr;
  const ratio = (x - chart.pad.left) / chart.plotW;
  const index = Math.max(0, Math.min(chart.points.length - 1, Math.round(ratio * (chart.points.length - 1))));
  const point = chart.points[index];
  const clampedX = chart.pad.left + (index / (chart.points.length - 1)) * chart.plotW;
  const y = chart.pad.top + (1 - (point.value - chart.min) / (chart.max - chart.min)) * chart.plotH;
  const ctx = chart.canvas.getContext("2d");
  ctx.save();
  ctx.strokeStyle = "rgba(22, 33, 31, 0.55)";
  ctx.lineWidth = 1 * chart.dpr;
  ctx.setLineDash([3 * chart.dpr, 4 * chart.dpr]);
  ctx.beginPath();
  ctx.moveTo(clampedX, chart.pad.top);
  ctx.lineTo(clampedX, chart.pad.top + chart.plotH);
  ctx.moveTo(chart.pad.left, y);
  ctx.lineTo(chart.pad.left + chart.plotW, y);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.beginPath();
  ctx.arc(clampedX, y, 5.5 * chart.dpr, 0, Math.PI * 2);
  ctx.fillStyle = "#fffdf8";
  ctx.fill();
  ctx.strokeStyle = chart.options.stroke;
  ctx.lineWidth = 2 * chart.dpr;
  ctx.stroke();
  ctx.restore();
  tooltip.style.display = "block";
  tooltip.style.left = `${event.clientX - rect.left + 14}px`;
  tooltip.style.top = `${event.clientY - rect.top + 14}px`;
  tooltip.innerHTML = `<strong>${chart.options.valueFormatter(point.value)}</strong><span>${formatDate(point.time)}</span>`;
}

function hideTooltip(key) {
  const chart = chartStore[key];
  if (chart?.rawBars) {
    drawAdvancedChart(key, chart.canvas, chart.rawBars, chart.options);
  }
  const tooltip = $(`#${key}Tooltip`);
  if (tooltip) tooltip.style.display = "none";
}

function bindEvents() {
  $("#riskButtons").addEventListener("click", (event) => {
    if (!event.target.matches("[data-risk]")) return;
    selectedRisk = event.target.dataset.risk;
    $$("[data-risk]").forEach((button) => {
      button.classList.toggle("active", button.dataset.risk === selectedRisk);
    });
    scheduleConfigSave();
  });

  $("#horizonButtons").addEventListener("click", (event) => {
    if (!event.target.matches("[data-horizon]")) return;
    selectedHorizon = event.target.dataset.horizon;
    $$("[data-horizon]").forEach((button) => {
      button.classList.toggle("active", button.dataset.horizon === selectedHorizon);
    });
    scheduleConfigSave();
  });

  $("#strategyButtons").addEventListener("click", (event) => {
    if (!event.target.matches("[data-strategy]")) return;
    selectedStrategy = event.target.dataset.strategy;
    $$("[data-strategy]").forEach((button) => {
      button.classList.toggle("active", button.dataset.strategy === selectedStrategy);
    });
    scheduleConfigSave();
  });

  $$(".tabs [data-view]").forEach((button) => {
    button.addEventListener("click", () => switchView(button.dataset.view));
  });

  $("#watchlistGrid").addEventListener("click", async (event) => {
    const card = event.target.closest("[data-symbol]");
    if (!card) return;
    await openMarketSymbol(card.dataset.symbol);
  });

  $("#marketRows").addEventListener("click", async (event) => {
    const row = event.target.closest("[data-symbol]");
    if (!row) return;
    await openMarketSymbol(row.dataset.symbol);
  });

  $("#positions").addEventListener("click", async (event) => {
    const row = event.target.closest("[data-position-symbol]");
    if (!row) return;
    await openMarketSymbol(row.dataset.positionSymbol);
  });

  $$(".chart-ranges [data-range]").forEach((button) => {
    button.addEventListener("click", async () => {
      selectedRange = button.dataset.range;
      selectedInterval = button.dataset.interval;
      $$(".chart-ranges [data-range]").forEach((item) => item.classList.toggle("active", item === button));
      await loadSymbolChart(selectedSymbol);
    });
  });

  $("#saveConfig").addEventListener("click", async () => {
    try {
      await saveConfig();
      await refreshMarket(true);
    } catch (error) {
      setStatus(error.message);
    }
  });
  ["#maxPositions", "#minTrade", "#startingCash", "#watchlist"].forEach((selector) => {
    $(selector).addEventListener("change", scheduleConfigSave);
  });
  ["#autoTrade", "#fractional"].forEach((selector) => {
    $(selector).addEventListener("change", scheduleConfigSave);
  });
  $("#runAgent").addEventListener("click", () => runAgent(false));
  $("#runDry").addEventListener("click", () => runAgent(true));
  $("#runBacktest").addEventListener("click", runBacktest);
  $("#resetAgent").addEventListener("click", resetAgent);
  $("#liveToggle").addEventListener("click", () => {
    if (liveEnabled) stopLive();
    else startLive();
  });
  $("#autoRun").addEventListener("click", () => {
    if (autoTimer) {
      clearInterval(autoTimer);
      autoTimer = null;
      $("#autoRun").textContent = "Auto Off";
      setStatus("Auto run stopped.");
      return;
    }
    const interval = agentIntervalMs();
    autoTimer = setInterval(() => runAgent(false), interval);
    $("#autoRun").textContent = `Auto ${agentIntervalLabel()}`;
    setStatus(`Auto run started. The agent checks the portfolio every ${agentIntervalLabel()}.`);
  });

  $("#symbolChart").addEventListener("mousemove", (event) => updateTooltip("symbol", event));
  $("#symbolChart").addEventListener("mouseleave", () => hideTooltip("symbol"));
  $("#equityChart").addEventListener("mousemove", (event) => updateTooltip("equity", event));
  $("#equityChart").addEventListener("mouseleave", () => hideTooltip("equity"));
  window.addEventListener("resize", () => {
    render();
    loadSymbolChart(selectedSymbol);
  });
}

bindEvents();
loadState()
  .then(startLive)
  .catch((error) => setStatus(error.message));
