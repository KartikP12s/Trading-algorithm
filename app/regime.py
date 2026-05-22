from app.indicators import realized_volatility, returns, sma


def detect_regime(closes: list[float]) -> dict:
    if len(closes) < 50:
        return {
            "name": "unknown",
            "label": "Not enough history",
            "detail": "Need at least 50 prices to classify the market regime.",
            "risk_multiplier": 0.85,
            "confirmation_bonus": 1,
        }

    recent = closes[-20:]
    price = closes[-1]
    sma20 = sma(closes, 20) or price
    sma50 = sma(closes, 50) or sma20
    ret20 = returns(closes, 20) or 0.0
    vol20 = realized_volatility(closes, 20) or 0.0
    range_width = ((max(recent) - min(recent)) / price) if price else 0.0
    trend_spread = (sma20 / sma50 - 1) if sma50 else 0.0

    if vol20 >= 0.42:
        return {
            "name": "high_volatility",
            "label": "High volatility",
            "detail": f"20-period annualized volatility is {vol20:.1%}; requiring cleaner confirmation.",
            "risk_multiplier": 0.60,
            "confirmation_bonus": 1,
        }
    if abs(ret20) < 0.025 and range_width < 0.075:
        return {
            "name": "choppy",
            "label": "Choppy range",
            "detail": f"20-period return is {ret20:.2%} inside a {range_width:.2%} range.",
            "risk_multiplier": 0.80,
            "confirmation_bonus": 1,
        }
    if trend_spread > 0.01 and ret20 > 0:
        return {
            "name": "uptrend",
            "label": "Uptrend",
            "detail": f"20-period average is above the 50-period average by {trend_spread:.2%}.",
            "risk_multiplier": 1.05,
            "confirmation_bonus": 0,
        }
    if trend_spread < -0.01 and ret20 < 0:
        return {
            "name": "downtrend",
            "label": "Downtrend",
            "detail": f"20-period average is below the 50-period average by {abs(trend_spread):.2%}.",
            "risk_multiplier": 0.70,
            "confirmation_bonus": 1,
        }
    return {
        "name": "mixed",
        "label": "Mixed",
        "detail": f"Trend spread is {trend_spread:.2%} and 20-period return is {ret20:.2%}.",
        "risk_multiplier": 0.90,
        "confirmation_bonus": 0,
    }
