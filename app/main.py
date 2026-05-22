from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.agent import TradingAgent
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


@app.get("/api/quote/{symbol}")
def get_quote(symbol: str) -> dict:
    try:
        return agent.market_data.get_quote(symbol.upper()).model_dump()
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
