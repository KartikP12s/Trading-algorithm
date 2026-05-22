from datetime import UTC, datetime

from app.broker import PaperBroker
from app.data_providers import MarketDataProvider, NewsProvider
from app.models import AgentConfig, Quote
from app.risk import get_risk_profile, target_allocation
from app.strategies import build_signals, ensemble_score


class TradingAgent:
    def __init__(self, market_data: MarketDataProvider, news_provider: NewsProvider, broker: PaperBroker) -> None:
        self.market_data = market_data
        self.news_provider = news_provider
        self.broker = broker

    def run_cycle(self, state: dict, dry_run: bool = False) -> dict:
        config = AgentConfig(**state["config"])
        symbols = [symbol.upper().strip() for symbol in config.watchlist if symbol.strip()]
        quotes: dict[str, Quote] = {}
        decisions = []

        for symbol in symbols:
            try:
                quotes[symbol] = self.market_data.get_quote(symbol)
            except RuntimeError as exc:
                decisions.append(
                    {
                        "symbol": symbol,
                        "action": "skip",
                        "confidence": 0.0,
                        "reason": str(exc),
                        "signals": [],
                        "news": [],
                    }
                )

        self.broker.mark_to_market(state, quotes)
        equity = float(state.get("equity", state.get("cash", 0.0)))

        for symbol, quote in quotes.items():
            history = self.market_data.get_history(symbol)
            closes = [bar.close for bar in history]
            if not closes:
                closes = [quote.price]
            news = self.news_provider.get_news(symbol)
            signals = build_signals(closes, news)
            score = ensemble_score(signals)

            position = state.get("positions", {}).get(symbol, {})
            current_weight = float(position.get("weight", 0.0))
            avg_cost = float(position.get("avg_cost", quote.price) or quote.price)
            stop_hit = self._stop_loss_hit(config.risk_level, quote.price, avg_cost, float(position.get("qty", 0.0)))
            target_weight = target_allocation(score, config.risk_level, current_weight, stop_hit)
            target_value = equity * target_weight
            current_value = float(position.get("market_value", 0.0))
            delta_value = target_value - current_value
            action, qty, reason = self._order_from_delta(
                delta_value=delta_value,
                price=quote.price,
                score=score,
                stop_hit=stop_hit,
                min_trade_value=config.min_trade_value,
                allow_fractional=config.allow_fractional,
            )

            order = None
            if action in {"buy", "sell"} and config.auto_trade_enabled and not dry_run:
                order = self.broker.execute_order(state, symbol, action, qty, quote.price, reason)

            decisions.append(
                {
                    "timestamp": datetime.now(UTC).isoformat(),
                    "symbol": symbol,
                    "quote": quote.model_dump(),
                    "action": action if order or dry_run else ("hold" if action in {"buy", "sell"} else action),
                    "confidence": round(score, 4),
                    "target_weight": round(target_weight, 4),
                    "current_weight": round(current_weight, 4),
                    "reason": reason if not stop_hit else f"Stop-loss triggered. {reason}",
                    "signals": [
                        {"name": signal.name, "score": round(signal.score, 4), "detail": signal.detail}
                        for signal in signals
                    ],
                    "news": [item.model_dump() for item in news[:5]],
                    "order": order.model_dump() if order else None,
                }
            )

        self.broker.mark_to_market(state, quotes)
        state["decisions"] = decisions
        state["last_run"] = datetime.now(UTC).isoformat()
        state.setdefault("equity_history", []).append(
            {
                "timestamp": state["last_run"],
                "equity": round(float(state.get("equity", 0.0)), 2),
                "cash": round(float(state.get("cash", 0.0)), 2),
            }
        )
        state["equity_history"] = state["equity_history"][-250:]
        return state

    def _stop_loss_hit(self, risk_level: str, price: float, avg_cost: float, qty: float) -> bool:
        if qty <= 0 or avg_cost <= 0:
            return False
        profile = get_risk_profile(risk_level)
        return ((price / avg_cost) - 1) <= -profile.stop_loss

    def _order_from_delta(
        self,
        delta_value: float,
        price: float,
        score: float,
        stop_hit: bool,
        min_trade_value: float,
        allow_fractional: bool,
    ) -> tuple[str, float, str]:
        if abs(delta_value) < min_trade_value and not stop_hit:
            return "hold", 0.0, f"Delta ${delta_value:,.0f} is below the minimum trade value."
        qty = abs(delta_value) / price
        if not allow_fractional:
            qty = int(qty)
        if qty <= 0:
            return "hold", 0.0, "Calculated order size is too small."
        if delta_value > 0 and score > 0:
            return "buy", qty, f"Positive ensemble score {score:.2f}; increasing target exposure."
        if delta_value < 0:
            return "sell", qty, f"Reducing exposure toward target; ensemble score {score:.2f}."
        return "hold", 0.0, "No actionable portfolio adjustment."
