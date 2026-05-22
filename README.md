# Trading Algorithm AI Agent

A local, professional paper-trading agent that connects to real market/news APIs when credentials are available, runs an explainable quant-style decision loop, and executes only fake-money trades in a simulated portfolio.

This project is for research, education, and simulation. It is not financial advice and it does not place real broker orders.

## What It Builds

- FastAPI backend for the agent, market data, news, portfolio state, and paper broker.
- Browser dashboard for watchlist, cash, risk level, auto-run cycles, positions, orders, and agent reasoning.
- Brokerage-style live terminal:
  - Watchlist prices refresh automatically.
  - Portfolio equity, position market values, and unrealized PnL re-mark while the page is open.
  - Intraday symbol charts use the free Yahoo Finance chart endpoint where available.
  - Market board, symbol detail, agent decisions, and order activity are separated into tabs.
- Live data adapters:
  - Finnhub quotes/news if `FINNHUB_API_KEY` is set.
  - Alpha Vantage quotes/history if `ALPHA_VANTAGE_API_KEY` is set.
  - NewsAPI headlines if `NEWS_API_KEY` is set.
  - Yahoo Finance public endpoints/RSS as a no-key fallback where available.
- Fake-money execution engine with cash, positions, average cost, realized/unrealized PnL, and order history.
- Risk controls for low/medium/high sizing, max allocation, minimum trade value, and stop-loss behavior.
- Agent behavior controls:
  - Trading style: frequent, short, medium, or long horizon.
  - Strategy preset: balanced, trend, mean reversion, momentum, or defensive.
  - Max open positions.
  - Risk-aware profit targets, stop-losses, trailing exits, cooldowns, and position trimming.

## Trading Algorithms Included

The first version includes these explainable algorithms:

- SMA crossover: trend following based on short vs. long moving averages.
- MACD trend: confirms directional pressure through exponential moving averages.
- RSI mean reversion: detects oversold/overbought pressure.
- Momentum: recent return strength over configurable lookback windows.
- Bollinger mean reversion: identifies stretched prices relative to a rolling band.
- Breakout/range: rewards confirmed moves through recent highs and penalizes breakdowns.
- Volatility filter: reduces conviction when realized volatility is high.
- News sentiment: lightweight headline scoring from market/news feeds.
- Ensemble allocator: combines strategy votes into one score and turns it into target portfolio exposure.
- Risk manager: caps position size, avoids oversized trades, and exits on stop-loss thresholds.

Common trading algorithms you can add next:

- MACD trend following.
- Pairs trading/statistical arbitrage.
- Kalman filter mean reversion.
- Cointegration basket trading.
- Market making with inventory control.
- VWAP/TWAP execution.
- Breakout/channel trading.
- Carry and term-structure strategies.
- Cross-sectional momentum.
- Volatility targeting.
- Risk parity allocation.
- Options Greeks/volatility surface strategies.
- Reinforcement learning policy agents.
- NLP event-driven strategies.
- Fundamental factor models.
- Regime-switching macro models.

## Quick Start

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`.

On Windows you can also start the server with:

```powershell
.\scripts\start-dev.ps1
```

## API Authentication

Create `.env` from `.env.example` and add keys as needed:

```env
FINNHUB_API_KEY=
ALPHA_VANTAGE_API_KEY=
NEWS_API_KEY=
```

No key is required to start the app. Without keys, it tries public Yahoo Finance quote/chart/RSS endpoints. Those endpoints are useful for local demos but are unofficial and can rate-limit or change.

For a production-grade version:

- Use Alpaca paper trading for broker-grade paper accounts and market data.
- Use a paid market data provider for stable real-time quotes.
- Store secrets in AWS Secrets Manager or Parameter Store.
- Run the backend on ECS/Fargate or App Runner.
- Store portfolio/order history in RDS or DynamoDB.
- Use EventBridge for scheduled agent cycles and CloudWatch for monitoring.

## How The Agent Works

1. Reads the watchlist and risk settings.
2. Pulls latest quotes, historical bars, and recent headlines.
3. Runs each strategy independently.
4. Scores the news headlines.
5. Combines all signals into one confidence score.
6. Converts confidence into a target allocation.
7. Applies risk limits.
8. Executes simulated buy/sell orders against the latest quote.
9. Persists portfolio, orders, and reasoning to `data/state.json`.

## Agent Controls

The agent is no longer a single generic allocator. Its behavior changes based on user settings:

- `Frequent`: lower conviction threshold, smaller positions, tight profit targets, tight stops, short cooldown.
- `Short`: active swing-trading behavior with moderate targets and stops.
- `Medium`: slower, higher-conviction trading with wider targets/stops.
- `Long`: highest conviction threshold, slower turnover, wider profit/stop bands.

Risk changes how much the agent can allocate and how aggressively it exits:

- `Low`: smaller positions, lower gross exposure, quicker risk exits.
- `Medium`: balanced allocation and exits.
- `High`: larger positions, higher exposure, wider stops, larger profit targets.

Strategy presets change the ensemble weights:

- `Balanced`: diversified signal blend.
- `Trend`: emphasizes moving-average and momentum signals.
- `Mean reversion`: emphasizes RSI and Bollinger stretch.
- `Momentum`: emphasizes recent strength and news.
- `Defensive`: gives extra weight to volatility filtering.

The agent checks automatically every 30 seconds when Auto is enabled. Trading style changes how it interprets signals and manages exits, not how often the process wakes up. User settings auto-save when changed so live refreshes do not revert the selected controls.

## Live Dashboard Behavior

The dashboard starts a free-first live mode automatically. It calls `/api/market/snapshot` every 3 seconds, fetches the latest available quotes in parallel, and re-marks the paper portfolio. This is polling, not a true exchange streaming feed, because free data sources usually do not provide reliable second-by-second WebSocket market data.

Useful endpoints:

- `GET /api/market/snapshot` refreshes watchlist quotes and portfolio marks.
- `GET /api/market/history/SPY?range=1d&interval=1m` returns intraday chart bars.
- `POST /api/agent/run` runs the AI agent decision cycle.

For a Robinhood-level production feed, add a real-time provider such as Alpaca Market Data, Polygon, IEX Cloud, Finnhub WebSocket, or another licensed market data vendor. Some free tiers are delayed, rate-limited, or restricted for redistribution.

What is necessary for true real-time:

- A licensed streaming market data feed, usually WebSocket-based.
- API keys and, for some asset classes/exchanges, a paid real-time data subscription.
- A backend WebSocket/SSE fanout layer so browsers do not directly expose provider secrets.
- Tick aggregation for charts, because raw ticks need to be transformed into 1s/1m bars.
- Clear handling for market hours: prices will not move every second after the market is closed, even with a real feed.

## Safety Boundaries

- Real broker execution is intentionally not implemented.
- The app does not guarantee data freshness or accuracy.
- Paper results can differ sharply from live trading because of latency, spreads, slippage, fees, liquidity, and survivorship bias.
