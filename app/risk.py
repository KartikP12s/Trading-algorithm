from dataclasses import dataclass


@dataclass
class RiskProfile:
    name: str
    max_symbol_allocation: float
    max_gross_exposure: float
    buy_threshold: float
    sell_threshold: float
    stop_loss: float
    take_profit: float
    trailing_stop: float
    trim_fraction: float


RISK_PROFILES = {
    "low": RiskProfile("low", 0.08, 0.35, 0.22, -0.15, 0.05, 0.035, 0.025, 0.45),
    "medium": RiskProfile("medium", 0.14, 0.65, 0.16, -0.12, 0.08, 0.060, 0.040, 0.60),
    "high": RiskProfile("high", 0.22, 0.95, 0.10, -0.08, 0.12, 0.095, 0.065, 0.75),
}


def get_risk_profile(name: str) -> RiskProfile:
    return RISK_PROFILES.get(name.lower(), RISK_PROFILES["medium"])


@dataclass
class HorizonProfile:
    name: str
    buy_threshold_adjustment: float
    sell_threshold_adjustment: float
    position_scale: float
    take_profit_multiplier: float
    stop_loss_multiplier: float
    trailing_stop_multiplier: float
    min_hold_minutes: int
    cooldown_minutes: int
    history_range: str
    history_interval: str


HORIZON_PROFILES = {
    "frequent": HorizonProfile("frequent", -0.07, 0.06, 0.75, 0.12, 0.18, 0.25, 0, 1, "1d", "1m"),
    "short": HorizonProfile("short", -0.03, 0.03, 0.75, 0.65, 0.70, 0.75, 15, 15, "5d", "5m"),
    "medium": HorizonProfile("medium", 0.02, -0.02, 1.00, 1.15, 1.05, 1.00, 240, 60, "1mo", "30m"),
    "long": HorizonProfile("long", 0.07, -0.06, 1.20, 1.85, 1.35, 1.25, 1440, 240, "6mo", "1d"),
}


def get_horizon_profile(name: str) -> HorizonProfile:
    return HORIZON_PROFILES.get(name.lower(), HORIZON_PROFILES["short"])


def target_allocation(score: float, risk_name: str, current_weight: float, stop_hit: bool) -> float:
    profile = get_risk_profile(risk_name)
    if stop_hit:
        return 0.0
    if score >= profile.buy_threshold:
        confidence = min(1.0, abs(score))
        return profile.max_symbol_allocation * max(0.35, confidence)
    if score <= profile.sell_threshold:
        return 0.0
    return min(current_weight, profile.max_symbol_allocation * 0.25)
