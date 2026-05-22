import os
from pathlib import Path

from dotenv import load_dotenv


ROOT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT_DIR / "data"
STATE_FILE = DATA_DIR / "state.json"

load_dotenv(ROOT_DIR / ".env")


def env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    try:
        return float(value)
    except ValueError:
        return default


def env_list(name: str, default: list[str]) -> list[str]:
    value = os.getenv(name)
    if not value:
        return default
    return [item.strip().upper() for item in value.split(",") if item.strip()]


class Settings:
    app_name = "Trading Algorithm AI Agent"
    starting_cash = env_float("STARTING_CASH", 100000.0)
    default_watchlist = env_list(
        "DEFAULT_WATCHLIST",
        ["SPY", "QQQ", "TLT", "GLD", "AAPL", "MSFT", "NVDA"],
    )
    finnhub_api_key = os.getenv("FINNHUB_API_KEY", "")
    alpha_vantage_api_key = os.getenv("ALPHA_VANTAGE_API_KEY", "")
    news_api_key = os.getenv("NEWS_API_KEY", "")
    request_timeout = 8


settings = Settings()
