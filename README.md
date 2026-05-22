# Trading Algorithm AI Agent

A local, professional paper-trading agent that connects to real market/news APIs when credentials are available, runs an explainable quant-style decision loop, and executes only fake-money trades in a simulated portfolio.

This project is for research, education, and simulation. It is not financial advice and it does not place real broker orders.

## What It Builds

- FastAPI backend for the agent, market data, news, portfolio state, and paper broker.
- Browser dashboard for watchlist, cash, risk level, auto-run cycles, positions, orders, and agent reasoning.
- Live data adapters:
  - Finnhub quotes/news if `FINNHUB_API_KEY` is set.
  - Alpha Vantage quotes/history if `ALPHA_VANTAGE_API_KEY` is set.
  - NewsAPI headlines if `NEWS_API_KEY` is set.
  - Yahoo Finance public endpoints/RSS as a no-key fallback where available.
- Fake-money execution engine with cash, positions, average cost, realized/unrealized PnL, and order history.
- Risk controls for low/medium/high sizing, max allocation, minimum trade value, and stop-loss behavior.

## Trading Algorithms Included

The first version includes these explainable algorithms:

- SMA crossover: trend following based on short vs. long moving averages.
- RSI mean reversion: detects oversold/overbought pressure.
- Momentum: recent return strength over configurable lookback windows.
- Bollinger mean reversion: identifies stretched prices relative to a rolling band.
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

## Safety Boundaries

- Real broker execution is intentionally not implemented.
- The app does not guarantee data freshness or accuracy.
- Paper results can differ sharply from live trading because of latency, spreads, slippage, fees, liquidity, and survivorship bias.
