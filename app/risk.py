from dataclasses import dataclass


@dataclass
class RiskProfile:
    name: str
    max_symbol_allocation: float
    max_gross_exposure: float
    buy_threshold: float
    sell_threshold: float
    stop_loss: float


RISK_PROFILES = {
    "low": RiskProfile("low", 0.08, 0.35, 0.22, -0.15, 0.05),
    "medium": RiskProfile("medium", 0.14, 0.65, 0.16, -0.12, 0.08),
    "high": RiskProfile("high", 0.22, 0.95, 0.10, -0.08, 0.12),
}


def get_risk_profile(name: str) -> RiskProfile:
    return RISK_PROFILES.get(name.lower(), RISK_PROFILES["medium"])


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
