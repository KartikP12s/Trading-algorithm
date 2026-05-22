const $ = (selector) => document.querySelector(selector);
const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 });

let state = null;
let selectedRisk = "medium";
let autoTimer = null;

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw new Error(detail.detail || `Request failed: ${response.status}`);
  }
  return response.json();
}

function setStatus(message) {
  $("#status").textContent = message;
}

function formatDate(value) {
  if (!value) return "Never";
  return new Date(value).toLocaleString();
}

function setBusy(isBusy) {
  ["#runAgent", "#runDry", "#saveConfig", "#resetAgent"].forEach((id) => {
    $(id).disabled = isBusy;
  });
}

async function loadState() {
  state = await api("/api/state");
  render();
}

async function saveConfig() {
  const payload = {
    watchlist: $("#watchlist").value
      .split(/[,\n]/)
      .map((symbol) => symbol.trim().toUpperCase())
      .filter(Boolean),
    risk_level: selectedRisk,
    starting_cash: Number($("#startingCash").value || 100000),
    min_trade_value: Number($("#minTrade").value || 250),
    allow_fractional: $("#fractional").checked,
    auto_trade_enabled: $("#autoTrade").checked,
  };
  state = await api("/api/config", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  setStatus("Config saved.");
  render();
}

async function runAgent(dryRun = false) {
  setBusy(true);
  try {
    await saveConfig();
    state = await api("/api/agent/run", {
      method: "POST",
      body: JSON.stringify({ dry_run: dryRun }),
    });
    setStatus(dryRun ? "Dry run complete. No orders were saved." : "Agent cycle complete.");
    render();
  } catch (error) {
    setStatus(error.message);
  } finally {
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
  } catch (error) {
    setStatus(error.message);
  } finally {
    setBusy(false);
  }
}

function render() {
  if (!state) return;
  const config = state.config;
  selectedRisk = config.risk_level;

  $("#equity").textContent = money.format(state.equity || state.initial_cash || 0);
  $("#cash").textContent = money.format(state.cash || 0);
  $("#pnl").textContent = money.format(state.total_pnl || 0);
  $("#pnl").className = (state.total_pnl || 0) >= 0 ? "green" : "red";
  $("#lastRun").textContent = formatDate(state.last_run);

  $("#watchlist").value = (config.watchlist || []).join(", ");
  $("#startingCash").value = config.starting_cash;
  $("#minTrade").value = config.min_trade_value;
  $("#autoTrade").checked = config.auto_trade_enabled;
  $("#fractional").checked = config.allow_fractional;

  document.querySelectorAll("[data-risk]").forEach((button) => {
    button.classList.toggle("active", button.dataset.risk === selectedRisk);
  });

  renderPositions();
  renderOrders();
  renderDecisions();
  drawEquityChart();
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
      <tr>
        <td>${position.symbol}</td>
        <td>${number.format(position.qty)}</td>
        <td>${money.format(position.avg_cost)}</td>
        <td>${money.format(position.market_price || 0)}</td>
        <td>${money.format(position.market_value || 0)}</td>
        <td class="${(position.unrealized_pnl || 0) >= 0 ? "green" : "red"}">${money.format(position.unrealized_pnl || 0)}</td>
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
    tbody.innerHTML = `<tr><td class="empty" colspan="6">No orders yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = orders
    .slice(0, 20)
    .map(
      (order) => `
      <tr>
        <td>${new Date(order.timestamp).toLocaleTimeString()}</td>
        <td class="${order.side === "buy" ? "green" : "red"}">${order.side.toUpperCase()}</td>
        <td>${order.symbol}</td>
        <td>${number.format(order.qty)}</td>
        <td>${money.format(order.price)}</td>
        <td>${money.format(order.notional)}</td>
      </tr>`,
    )
    .join("");
}

function renderDecisions() {
  const decisions = state.decisions || [];
  $("#decisionCount").textContent = `${decisions.length} signals`;
  const providerNames = [...new Set(decisions.map((item) => item.quote?.provider).filter(Boolean))];
  $("#providerStatus").textContent = providerNames.length ? providerNames.join(", ") : "Providers pending";
  const wrap = $("#decisions");
  if (!decisions.length) {
    wrap.innerHTML = `<div class="empty">Run the agent to generate decisions.</div>`;
    return;
  }
  wrap.innerHTML = decisions
    .map((decision) => {
      const action = (decision.action || "hold").toLowerCase();
      const signals = decision.signals || [];
      return `
        <article class="decision">
          <div class="decision-head">
            <div class="symbol-line">
              <span class="symbol">${decision.symbol}</span>
              <span class="badge ${action}">${action}</span>
              <span class="confidence">${money.format(decision.quote?.price || 0)} · target ${(decision.target_weight * 100).toFixed(2)}%</span>
            </div>
            <span class="confidence">${(decision.confidence * 100).toFixed(1)}%</span>
          </div>
          <p class="reason">${decision.reason}</p>
          <div class="signal-grid">
            ${signals
              .map(
                (signal) => `
                <div class="signal">
                  <strong>${signal.name} · ${(signal.score * 100).toFixed(0)}%</strong>
                  ${signal.detail}
                </div>`,
              )
              .join("")}
          </div>
        </article>`;
    })
    .join("");
}

function drawEquityChart() {
  const canvas = $("#equityChart");
  const ctx = canvas.getContext("2d");
  const data = state.equity_history || [];
  const width = canvas.width;
  const height = canvas.height;
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#fbf7ee";
  ctx.fillRect(0, 0, width, height);
  ctx.strokeStyle = "#d8d2c5";
  ctx.lineWidth = 1;
  for (let i = 1; i < 4; i += 1) {
    const y = (height / 4) * i;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
    ctx.stroke();
  }
  if (data.length < 2) {
    ctx.fillStyle = "#65706d";
    ctx.font = "15px system-ui";
    ctx.fillText("Equity history appears after two agent cycles.", 24, 42);
    return;
  }
  const values = data.map((point) => point.equity);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const spread = Math.max(1, max - min);
  ctx.strokeStyle = "#0f766e";
  ctx.lineWidth = 3;
  ctx.beginPath();
  values.forEach((value, index) => {
    const x = (index / (values.length - 1)) * (width - 32) + 16;
    const y = height - 18 - ((value - min) / spread) * (height - 36);
    if (index === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

$("#riskButtons").addEventListener("click", (event) => {
  if (!event.target.matches("[data-risk]")) return;
  selectedRisk = event.target.dataset.risk;
  document.querySelectorAll("[data-risk]").forEach((button) => {
    button.classList.toggle("active", button.dataset.risk === selectedRisk);
  });
});

$("#saveConfig").addEventListener("click", async () => {
  try {
    await saveConfig();
  } catch (error) {
    setStatus(error.message);
  }
});
$("#runAgent").addEventListener("click", () => runAgent(false));
$("#runDry").addEventListener("click", () => runAgent(true));
$("#resetAgent").addEventListener("click", resetAgent);
$("#autoRun").addEventListener("click", () => {
  if (autoTimer) {
    clearInterval(autoTimer);
    autoTimer = null;
    $("#autoRun").textContent = "Auto Off";
    setStatus("Auto run stopped.");
    return;
  }
  autoTimer = setInterval(() => runAgent(false), 60000);
  $("#autoRun").textContent = "Auto On";
  setStatus("Auto run started. The agent runs every 60 seconds.");
});

loadState().catch((error) => setStatus(error.message));
