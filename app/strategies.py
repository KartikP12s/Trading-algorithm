from dataclasses import dataclass

from app.indicators import ema, realized_volatility, returns, rsi, sma, stdev
from app.models import NewsItem


@dataclass
class StrategySignal:
    name: str
    score: float
    detail: str


POSITIVE_WORDS = {
    "beat",
    "beats",
    "bull",
    "bullish",
    "growth",
    "upgrade",
    "surge",
    "rally",
    "record",
    "profit",
    "strong",
    "optimism",
    "accelerate",
    "expansion",
    "approval",
}

NEGATIVE_WORDS = {
    "miss",
    "bear",
    "bearish",
    "downgrade",
    "fall",
    "falls",
    "plunge",
    "loss",
    "weak",
    "warning",
    "probe",
    "lawsuit",
    "recession",
    "inflation",
    "default",
    "risk",
}


def clamp(value: float, lower: float = -1.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, value))


def moving_average_signal(closes: list[float]) -> StrategySignal:
    fast = sma(closes, 10)
    slow = sma(closes, 30)
    if fast is None or slow is None or slow == 0:
        return StrategySignal("SMA crossover", 0.0, "Not enough history for 10/30 day averages.")
    spread = (fast / slow) - 1
    score = clamp(spread * 20)
    direction = "above" if fast >= slow else "below"
    return StrategySignal("SMA crossover", score, f"10-day average is {direction} 30-day by {spread:.2%}.")


def rsi_signal(closes: list[float]) -> StrategySignal:
    value = rsi(closes)
    if value is None:
        return StrategySignal("RSI mean reversion", 0.0, "Not enough history for RSI.")
    if value < 30:
        score = (30 - value) / 30
        detail = f"RSI {value:.1f} is oversold."
    elif value > 70:
        score = -((value - 70) / 30)
        detail = f"RSI {value:.1f} is overbought."
    else:
        score = 0.0
        detail = f"RSI {value:.1f} is neutral."
    return StrategySignal("RSI mean reversion", clamp(score), detail)


def momentum_signal(closes: list[float]) -> StrategySignal:
    one_month = returns(closes, 21)
    if one_month is None:
        return StrategySignal("Momentum", 0.0, "Not enough history for 21-day momentum.")
    score = clamp(one_month * 8)
    direction = "positive" if one_month >= 0 else "negative"
    return StrategySignal("Momentum", score, f"21-day momentum is {direction} at {one_month:.2%}.")


def macd_signal(closes: list[float]) -> StrategySignal:
    fast = ema(closes, 12)
    slow = ema(closes, 26)
    if fast is None or slow is None or slow == 0:
        return StrategySignal("MACD trend", 0.0, "Not enough history for MACD.")
    macd = fast - slow
    score = clamp((macd / slow) * 45)
    direction = "positive" if score >= 0 else "negative"
    return StrategySignal("MACD trend", score, f"MACD pressure is {direction} at {macd:.2f}.")


def breakout_signal(closes: list[float]) -> StrategySignal:
    if len(closes) < 22:
        return StrategySignal("Breakout", 0.0, "Not enough history for breakout range.")
    previous_range = closes[-22:-1]
    high = max(previous_range)
    low = min(previous_range)
    price = closes[-1]
    if high == low:
        return StrategySignal("Breakout", 0.0, "Recent range is too flat.")
    if price > high:
        score = clamp(((price / high) - 1) * 35)
        return StrategySignal("Breakout", max(0.15, score), f"Price broke above the recent range high by {(price / high - 1):.2%}.")
    if price < low:
        score = clamp(-(((low / price) - 1) * 35))
        return StrategySignal("Breakout", min(-0.15, score), f"Price broke below the recent range low by {(low / price - 1):.2%}.")
    location = ((price - low) / (high - low)) - 0.5
    return StrategySignal("Breakout", clamp(location * 0.35), "Price is inside the recent range.")


def bollinger_signal(closes: list[float]) -> StrategySignal:
    mean = sma(closes, 20)
    sigma = stdev(closes, 20)
    if mean is None or sigma is None or sigma == 0:
        return StrategySignal("Bollinger mean reversion", 0.0, "Not enough history for Bollinger bands.")
    z_score = (closes[-1] - mean) / (2 * sigma)
    score = clamp(-z_score)
    return StrategySignal("Bollinger mean reversion", score, f"Price is {z_score:.2f} half-band units from the 20-day mean.")


def volatility_signal(closes: list[float]) -> StrategySignal:
    vol = realized_volatility(closes)
    if vol is None:
        return StrategySignal("Volatility filter", 0.0, "Not enough history for realized volatility.")
    if vol > 0.45:
        score = -0.35
    elif vol > 0.30:
        score = -0.15
    else:
        score = 0.10
    return StrategySignal("Volatility filter", score, f"Annualized 20-day volatility is {vol:.1%}.")


def news_sentiment_signal(news: list[NewsItem]) -> StrategySignal:
    if not news:
        return StrategySignal("News sentiment", 0.0, "No recent headlines available.")
    total = 0
    hits = 0
    for item in news[:10]:
        words = {word.strip(".,:;!?()[]{}\"'").lower() for word in item.title.split()}
        total += len(words & POSITIVE_WORDS)
        total -= len(words & NEGATIVE_WORDS)
        hits += 1
    score = clamp(total / max(4, hits))
    if score > 0:
        tone = "positive"
    elif score < 0:
        tone = "negative"
    else:
        tone = "mixed"
    return StrategySignal("News sentiment", score, f"Recent headlines look {tone}.")


def build_signals(closes: list[float], news: list[NewsItem]) -> list[StrategySignal]:
    return [
        moving_average_signal(closes),
        macd_signal(closes),
        rsi_signal(closes),
        momentum_signal(closes),
        bollinger_signal(closes),
        breakout_signal(closes),
        volatility_signal(closes),
        news_sentiment_signal(news),
    ]


STRATEGY_PRESETS = {
    "balanced": {
        "SMA crossover": 0.24,
        "MACD trend": 0.12,
        "RSI mean reversion": 0.17,
        "Momentum": 0.18,
        "Bollinger mean reversion": 0.10,
        "Breakout": 0.08,
        "Volatility filter": 0.08,
        "News sentiment": 0.03,
    },
    "trend": {
        "SMA crossover": 0.28,
        "MACD trend": 0.22,
        "RSI mean reversion": 0.05,
        "Momentum": 0.25,
        "Bollinger mean reversion": 0.03,
        "Breakout": 0.12,
        "Volatility filter": 0.08,
        "News sentiment": 0.02,
    },
    "mean_reversion": {
        "SMA crossover": 0.10,
        "MACD trend": 0.05,
        "RSI mean reversion": 0.32,
        "Momentum": 0.08,
        "Bollinger mean reversion": 0.32,
        "Breakout": 0.03,
        "Volatility filter": 0.08,
        "News sentiment": 0.02,
    },
    "momentum": {
        "SMA crossover": 0.18,
        "MACD trend": 0.17,
        "RSI mean reversion": 0.05,
        "Momentum": 0.34,
        "Bollinger mean reversion": 0.04,
        "Breakout": 0.14,
        "Volatility filter": 0.06,
        "News sentiment": 0.02,
    },
    "defensive": {
        "SMA crossover": 0.18,
        "MACD trend": 0.10,
        "RSI mean reversion": 0.16,
        "Momentum": 0.16,
        "Bollinger mean reversion": 0.15,
        "Breakout": 0.05,
        "Volatility filter": 0.28,
        "News sentiment": 0.02,
    },
}


def ensemble_score(signals: list[StrategySignal], preset: str = "balanced") -> float:
    weights = STRATEGY_PRESETS.get(preset, STRATEGY_PRESETS["balanced"])
    weighted = sum(signal.score * weights.get(signal.name, 0.0) for signal in signals)
    return clamp(weighted)
