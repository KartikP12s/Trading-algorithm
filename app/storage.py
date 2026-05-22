import json
from copy import deepcopy
from pathlib import Path
from threading import Lock

from app.models import AgentConfig
from app.settings import STATE_FILE, settings


OLD_DEFAULT_WATCHLIST = ["SPY", "QQQ", "TLT", "GLD", "AAPL", "MSFT", "NVDA"]

DEFAULT_STATE = {
    "config": AgentConfig(
        watchlist=settings.default_watchlist,
        starting_cash=settings.starting_cash,
    ).model_dump(),
    "cash": settings.starting_cash,
    "initial_cash": settings.starting_cash,
    "positions": {},
    "orders": [],
    "decisions": [],
    "equity_history": [],
    "realized_pnl": 0.0,
    "realized_by_symbol": {},
    "unrealized_pnl": 0.0,
    "last_trade_by_symbol": {},
    "last_run": None,
}


class JsonStateStore:
    def __init__(self, path: Path = STATE_FILE) -> None:
        self.path = path
        self.lock = Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> dict:
        with self.lock:
            if not self.path.exists():
                return deepcopy(DEFAULT_STATE)
            try:
                with self.path.open("r", encoding="utf-8") as handle:
                    state = json.load(handle)
            except (json.JSONDecodeError, OSError):
                return deepcopy(DEFAULT_STATE)
        return self._with_defaults(state)

    def save(self, state: dict) -> dict:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("w", encoding="utf-8") as handle:
                json.dump(state, handle, indent=2)
        return state

    def reset(self, config: AgentConfig | None = None) -> dict:
        state = deepcopy(DEFAULT_STATE)
        if config is not None:
            state["config"] = config.model_dump()
            state["cash"] = config.starting_cash
            state["initial_cash"] = config.starting_cash
        return self.save(state)

    def _with_defaults(self, state: dict) -> dict:
        merged = deepcopy(DEFAULT_STATE)
        merged.update(state)
        config = merged.get("config") or {}
        merged["config"] = AgentConfig(**{**DEFAULT_STATE["config"], **config}).model_dump()
        if merged["config"].get("watchlist") == OLD_DEFAULT_WATCHLIST:
            merged["config"]["watchlist"] = settings.default_watchlist
        return merged
