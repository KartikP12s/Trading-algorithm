from pathlib import Path

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.agent import TradingAgent
from app.backtesting import run_symbol_backtest, run_walk_forward, summarize_portfolio_backtests
from app.broker import PaperBroker
from app.data_providers import MarketDataProvider, NewsProvider
from app.models import AgentConfig, ConfigUpdate, RunRequest
from app.storage import JsonStateStore


APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"

app = FastAPI(title="Trading Algorithm AI Agent", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

store = JsonStateStore()
broker = PaperBroker()
agent = TradingAgent(MarketDataProvider(), NewsProvider(), broker)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/state")
def get_state() -> dict:
    state = store.load()
    broker.mark_to_market(state, {})
    return state


@app.post("/api/config")
def update_config(update: ConfigUpdate) -> dict:
    state = store.load()
    current = AgentConfig(**state["config"])
    updated = current.model_copy(update=update.model_dump(exclude_none=True))
    updated.watchlist = [symbol.strip().upper() for symbol in updated.watchlist if symbol.strip()]
    if updated.risk_level not in {"low", "medium", "high"}:
        raise HTTPException(status_code=400, detail="risk_level must be low, medium, or high")
    if updated.trading_horizon not in {"frequent", "short", "medium", "long"}:
        raise HTTPException(status_code=400, detail="trading_horizon must be frequent, short, medium, or long")
    if updated.strategy_preset not in {"balanced", "trend", "mean_reversion", "momentum", "defensive"}:
        raise HTTPException(status_code=400, detail="strategy_preset is invalid")
    updated.max_positions = max(1, min(25, int(updated.max_positions)))
    state["config"] = updated.model_dump()
    store.save(state)
    return state


@app.post("/api/agent/run")
def run_agent(request: RunRequest) -> dict:
    state = store.load()
    state = agent.run_cycle(state, dry_run=request.dry_run)
    if not request.dry_run:
        store.save(state)
    return state


@app.post("/api/agent/reset")
def reset_agent() -> dict:
    current_config = AgentConfig(**store.load()["config"])
    return store.reset(current_config)


@app.get("/api/agent/backtest")
def backtest_agent(
    symbols: str | None = None,
    range_value: str = Query("1y", alias="range"),
) -> dict:
    state = store.load()
    config = AgentConfig(**state["config"])
    selected = (
        [symbol.strip().upper() for symbol in symbols.split(",") if symbol.strip()]
        if symbols
        else [symbol.strip().upper() for symbol in config.watchlist if symbol.strip()]
    )
    selected = selected[:20]
    range_value = range_value if range_value in {"6mo", "1y"} else "1y"

    def fetch_history(symbol: str):
        bars = agent.market_data.get_intraday_history(symbol, range_value=range_value, interval="1d")
        if not bars:
            bars = agent.market_data.get_history(symbol)
        return symbol, bars

    histories = {}
    errors = {}
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(selected)))) as executor:
        futures = [executor.submit(fetch_history, symbol) for symbol in selected]
        for future in as_completed(futures):
            try:
                symbol, bars = future.result()
                histories[symbol] = bars
            except RuntimeError as exc:
                errors["unknown"] = str(exc)

    results = [
        run_symbol_backtest(symbol, histories.get(symbol, []), config, starting_cash=float(config.starting_cash))
        for symbol in selected
    ]
    walk_forward = [run_walk_forward(symbol, histories.get(symbol, []), config) for symbol in selected]
    return {
        "timestamp": datetime.now(UTC).isoformat(),
        "range": range_value,
        "settings": config.model_dump(),
        "summary": summarize_portfolio_backtests(results, walk_forward),
        "symbols": results,
        "walk_forward": walk_forward,
        "errors": errors,
    }


@app.get("/api/quote/{symbol}")
def get_quote(symbol: str) -> dict:
    try:
        return agent.market_data.get_quote(symbol.upper()).model_dump()
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/market/snapshot")
def get_market_snapshot() -> dict:
    state = store.load()
    symbols = sorted(
        {
            *state["config"].get("watchlist", []),
            *state.get("positions", {}).keys(),
        }
    )
    quote_models = {}
    quote_payloads = {}
    errors = {}

    def fetch_quote(symbol: str):
        return symbol, agent.market_data.get_quote(symbol)

    with ThreadPoolExecutor(max_workers=min(8, max(1, len(symbols)))) as executor:
        futures = [executor.submit(fetch_quote, symbol) for symbol in symbols]
        for future in as_completed(futures):
            try:
                symbol, quote = future.result()
                quote_models[symbol] = quote
                quote_payloads[symbol] = quote.model_dump()
            except RuntimeError as exc:
                message = str(exc)
                missing_symbol = message.split(" for ")[-1].rstrip(".") if " for " in message else "unknown"
                errors[missing_symbol] = message

    broker.mark_to_market(state, quote_models)
    state.setdefault("equity_history", []).append(
        {
            "timestamp": datetime.now(UTC).isoformat(),
            "equity": round(float(state.get("equity", 0.0)), 2),
            "cash": round(float(state.get("cash", 0.0)), 2),
        }
    )
    state["equity_history"] = state["equity_history"][-500:]
    store.save(state)
    return {
        "timestamp": datetime.now(UTC).isoformat(),
        "quotes": quote_payloads,
        "errors": errors,
        "state": state,
    }


@app.get("/api/market/history/{symbol}")
def get_market_history(
    symbol: str,
    range_value: str = Query("1d", alias="range"),
    interval: str = "1m",
) -> dict:
    bars = agent.market_data.get_intraday_history(symbol.upper(), range_value=range_value, interval=interval)
    return {
        "symbol": symbol.upper(),
        "range": range_value,
        "interval": interval,
        "bars": [bar.model_dump() for bar in bars],
    }
