from pydantic import BaseModel, Field


class AgentConfig(BaseModel):
    watchlist: list[str] = Field(default_factory=list)
    risk_level: str = "medium"
    trading_horizon: str = "short"
    strategy_preset: str = "balanced"
    max_positions: int = 8
    starting_cash: float = 100000.0
    min_trade_value: float = 250.0
    allow_fractional: bool = True
    auto_trade_enabled: bool = True


class ConfigUpdate(BaseModel):
    watchlist: list[str] | None = None
    risk_level: str | None = None
    trading_horizon: str | None = None
    strategy_preset: str | None = None
    max_positions: int | None = None
    starting_cash: float | None = None
    min_trade_value: float | None = None
    allow_fractional: bool | None = None
    auto_trade_enabled: bool | None = None


class RunRequest(BaseModel):
    dry_run: bool = False


class Position(BaseModel):
    symbol: str
    qty: float
    avg_cost: float
    market_price: float = 0.0
    market_value: float = 0.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    weight: float = 0.0


class Order(BaseModel):
    timestamp: str
    symbol: str
    side: str
    qty: float
    price: float
    notional: float
    reason: str


class Quote(BaseModel):
    symbol: str
    price: float
    change_percent: float = 0.0
    previous_close: float | None = None
    provider: str = "unknown"
    timestamp: str


class Bar(BaseModel):
    timestamp: str
    close: float


class NewsItem(BaseModel):
    title: str
    source: str = "unknown"
    url: str | None = None
    published_at: str | None = None
