from datetime import UTC, datetime

from app.broker import PaperBroker
from app.data_providers import MarketDataProvider, NewsProvider
from app.models import AgentConfig, Quote
from app.regime import detect_regime
from app.risk import get_horizon_profile, get_risk_profile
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
        gross_exposure = sum(float(position.get("market_value", 0.0)) for position in state.get("positions", {}).values())
        open_positions = len(state.get("positions", {}))

        analyses = []
        for symbol, quote in quotes.items():
            history = self._history_for_config(symbol, config)
            closes = [bar.close for bar in history]
            if not closes:
                closes = [quote.price]
            news = self.news_provider.get_news(symbol)
            signals = build_signals(closes, news)
            score = ensemble_score(signals, config.strategy_preset)
            positive_confirmations = sum(1 for signal in signals if signal.name != "News sentiment" and signal.score >= 0.12)
            negative_confirmations = sum(1 for signal in signals if signal.name != "News sentiment" and signal.score <= -0.12)
            position = state.get("positions", {}).get(symbol, {})
            qty_held = float(position.get("qty", 0.0))
            analyses.append(
                {
                    "symbol": symbol,
                    "quote": quote,
                    "news": news,
                    "signals": signals,
                    "score": score,
                    "positive_confirmations": positive_confirmations,
                    "negative_confirmations": negative_confirmations,
                    "regime": detect_regime(closes),
                    "position": position,
                    "qty_held": qty_held,
                }
            )

        analyses.sort(key=lambda item: (0 if item["qty_held"] > 0 else 1, -item["score"]))

        for analysis in analyses:
            symbol = analysis["symbol"]
            quote = analysis["quote"]
            news = analysis["news"]
            signals = analysis["signals"]
            score = analysis["score"]
            positive_confirmations = analysis["positive_confirmations"]
            negative_confirmations = analysis["negative_confirmations"]
            regime = analysis["regime"]
            position = analysis["position"]
            current_weight = float(position.get("weight", 0.0))
            avg_cost = float(position.get("avg_cost", quote.price) or quote.price)
            qty_held = float(position.get("qty", 0.0))
            action, target_weight, reason = self._policy_decision(
                config=config,
                score=score,
                quote=quote,
                position=position,
                state=state,
                current_weight=current_weight,
                gross_exposure=gross_exposure,
                equity=equity,
                open_positions=open_positions,
                symbol=symbol,
                positive_confirmations=positive_confirmations,
                negative_confirmations=negative_confirmations,
                regime=regime,
            )
            target_value = equity * target_weight
            current_value = float(position.get("market_value", 0.0))
            if action == "sell":
                delta_value = current_value - target_value
            else:
                delta_value = target_value - current_value
            action, order_qty, sizing_reason = self._order_from_delta(
                action=action,
                delta_value=delta_value,
                held_qty=qty_held,
                price=quote.price,
                min_trade_value=config.min_trade_value,
                allow_fractional=config.allow_fractional,
            )
            if sizing_reason:
                reason = f"{reason} {sizing_reason}"

            order = None
            had_position = qty_held > 0
            if action in {"buy", "sell"} and config.auto_trade_enabled and not dry_run:
                order = self.broker.execute_order(state, symbol, action, order_qty, quote.price, reason)
                if order:
                    if action == "buy" and not had_position:
                        open_positions += 1
                    if action == "sell" and symbol not in state.get("positions", {}):
                        open_positions = max(0, open_positions - 1)
                    gross_exposure += order.notional if action == "buy" else -order.notional
                    gross_exposure = max(0.0, gross_exposure)
            elif action in {"buy", "sell"} and dry_run:
                projected_notional = order_qty * quote.price
                if action == "buy" and not had_position:
                    open_positions += 1
                if action == "sell" and had_position and order_qty >= qty_held:
                    open_positions = max(0, open_positions - 1)
                gross_exposure += projected_notional if action == "buy" else -projected_notional
                gross_exposure = max(0.0, gross_exposure)

            decisions.append(
                {
                    "timestamp": datetime.now(UTC).isoformat(),
                    "symbol": symbol,
                    "quote": quote.model_dump(),
                    "action": action if order or dry_run else ("hold" if action in {"buy", "sell"} else action),
                    "confidence": round(score, 4),
                    "target_weight": round(target_weight, 4),
                    "current_weight": round(current_weight, 4),
                    "reason": reason,
                    "confirmations": {
                        "positive": positive_confirmations,
                        "negative": negative_confirmations,
                    },
                    "regime": regime,
                    "agent_settings": {
                        "horizon": config.trading_horizon,
                        "strategy": config.strategy_preset,
                        "risk": config.risk_level,
                    },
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

    def _history_for_config(self, symbol: str, config: AgentConfig):
        horizon = get_horizon_profile(config.trading_horizon)
        if config.trading_horizon in {"frequent", "short"}:
            history = self.market_data.get_intraday_history(
                symbol,
                range_value=horizon.history_range,
                interval=horizon.history_interval,
            )
            if history:
                return history
        return self.market_data.get_history(symbol)

    def _policy_decision(
        self,
        config: AgentConfig,
        score: float,
        quote: Quote,
        position: dict,
        state: dict,
        current_weight: float,
        gross_exposure: float,
        equity: float,
        open_positions: int,
        symbol: str,
        positive_confirmations: int,
        negative_confirmations: int,
        regime: dict,
    ) -> tuple[str, float, str]:
        risk = get_risk_profile(config.risk_level)
        horizon = get_horizon_profile(config.trading_horizon)
        buy_threshold = max(0.02, risk.buy_threshold + horizon.buy_threshold_adjustment)
        sell_threshold = min(-0.02, risk.sell_threshold + horizon.sell_threshold_adjustment)
        max_symbol_weight = min(risk.max_symbol_allocation, risk.max_symbol_allocation * horizon.position_scale)
        max_symbol_weight *= float(regime.get("risk_multiplier", 1.0))
        qty = float(position.get("qty", 0.0))
        avg_cost = float(position.get("avg_cost", quote.price) or quote.price)
        highest_price = float(position.get("highest_price", quote.price) or quote.price)
        pnl_percent = ((quote.price / avg_cost) - 1) if qty > 0 and avg_cost else 0.0
        drawdown_from_high = ((quote.price / highest_price) - 1) if qty > 0 and highest_price else 0.0
        take_profit = risk.take_profit * horizon.take_profit_multiplier
        stop_loss = risk.stop_loss * horizon.stop_loss_multiplier
        trailing_stop = risk.trailing_stop * horizon.trailing_stop_multiplier
        can_exit = self._position_age_minutes(position) >= horizon.min_hold_minutes
        cooldown_active = self._cooldown_active(position, state, symbol, horizon.cooldown_minutes)

        if qty > 0:
            if pnl_percent <= -stop_loss:
                return "sell", 0.0, f"Risk exit: loss {pnl_percent:.2%} breached {stop_loss:.2%} stop for {config.trading_horizon}/{config.risk_level} mode."
            if drawdown_from_high <= -trailing_stop and pnl_percent > 0:
                return "sell", 0.0, f"Trailing exit: gave back {abs(drawdown_from_high):.2%} from the position high after being profitable."
            if can_exit and pnl_percent >= take_profit:
                trim_weight = current_weight * (1 - risk.trim_fraction)
                return "sell", max(0.0, trim_weight), f"Profit-taking: gain {pnl_percent:.2%} reached {take_profit:.2%}; trimming {risk.trim_fraction:.0%} of the position."
            if can_exit and score <= sell_threshold and (pnl_percent >= 0 or negative_confirmations >= 4):
                return "sell", 0.0, f"Signal exit: score {score:.2f} with {negative_confirmations} negative confirmations; avoiding weak holds."
            if can_exit and score <= sell_threshold and pnl_percent < 0:
                return "hold", current_weight, f"Loss protection: score {score:.2f} is weak, but loss {pnl_percent:.2%} has not breached stop {stop_loss:.2%}; holding instead of realizing a small loss."
            if score >= buy_threshold * 1.35 and current_weight < max_symbol_weight * 0.80 and not cooldown_active:
                add_weight = min(max_symbol_weight, current_weight + (max_symbol_weight * 0.25))
                return "buy", add_weight, f"Adding to winner: score {score:.2f} is strongly above threshold {buy_threshold:.2f}."
            return "hold", current_weight, f"Holding: score {score:.2f}, PnL {pnl_percent:.2%}, profit target {take_profit:.2%}, stop {stop_loss:.2%}."

        if cooldown_active:
            return "hold", 0.0, f"Cooling down after a recent trade; {config.trading_horizon} mode waits {horizon.cooldown_minutes} minutes."
        if open_positions >= config.max_positions:
            return "hold", 0.0, f"Max positions reached ({config.max_positions}); no new entry."
        if equity > 0 and (gross_exposure / equity) >= risk.max_gross_exposure:
            return "hold", 0.0, f"Gross exposure cap reached for {config.risk_level} risk."
        required_confirmations = 2 if config.trading_horizon in {"frequent", "short"} else 3
        confirmation_bonus = int(regime.get("confirmation_bonus", 0))
        if config.trading_horizon == "frequent" and config.risk_level == "high" and regime.get("name") == "choppy":
            confirmation_bonus = 0
        required_confirmations += confirmation_bonus
        if (
            config.trading_horizon == "frequent"
            and config.risk_level == "high"
            and regime.get("name") not in {"downtrend", "high_volatility"}
            and score >= buy_threshold * 2
        ):
            required_confirmations = min(required_confirmations, 1)
        if regime.get("name") == "downtrend" and config.strategy_preset not in {"mean_reversion", "defensive"}:
            return "hold", 0.0, f"No entry: {regime.get('label', 'Downtrend')} detected; waiting for stronger conditions."
        if score >= buy_threshold and positive_confirmations >= required_confirmations:
            confidence_floor = 0.25
            if config.trading_horizon == "frequent":
                confidence_floor = 0.35
            if config.trading_horizon == "frequent" and config.risk_level == "high":
                confidence_floor = 0.55
            confidence = min(1.0, max(confidence_floor, abs(score)))
            target_weight = max_symbol_weight * confidence
            return "buy", target_weight, f"Entry: {config.strategy_preset} score {score:.2f} cleared {buy_threshold:.2f} with {positive_confirmations} confirmations in {regime.get('label', 'current')} regime."
        if score >= buy_threshold:
            return "hold", 0.0, f"No entry: score {score:.2f} cleared threshold, but only {positive_confirmations}/{required_confirmations} confirmations agreed."
        return "hold", 0.0, f"No entry: score {score:.2f} is below buy threshold {buy_threshold:.2f}; {positive_confirmations} positive confirmations."

    def _order_from_delta(
        self,
        action: str,
        delta_value: float,
        held_qty: float,
        price: float,
        min_trade_value: float,
        allow_fractional: bool,
    ) -> tuple[str, float, str]:
        if action not in {"buy", "sell"}:
            return action, 0.0, ""
        if abs(delta_value) < min_trade_value:
            return "hold", 0.0, f"Order delta ${delta_value:,.0f} is below the minimum trade value."
        qty = abs(delta_value) / price
        if not allow_fractional:
            qty = int(qty)
        if action == "sell":
            qty = min(qty, held_qty)
        if qty <= 0:
            return "hold", 0.0, "Calculated order size is too small."
        return action, qty, ""

    def _position_age_minutes(self, position: dict) -> float:
        opened_at = position.get("opened_at")
        if not opened_at:
            return 999999.0
        try:
            opened = datetime.fromisoformat(opened_at)
        except ValueError:
            return 999999.0
        return (datetime.now(UTC) - opened).total_seconds() / 60

    def _cooldown_active(self, position: dict, state: dict, symbol: str, cooldown_minutes: int) -> bool:
        last_trade_at = position.get("last_trade_at") or state.get("last_trade_by_symbol", {}).get(symbol)
        if not last_trade_at or cooldown_minutes <= 0:
            return False
        try:
            last_trade = datetime.fromisoformat(last_trade_at)
        except ValueError:
            return False
        return (datetime.now(UTC) - last_trade).total_seconds() < cooldown_minutes * 60
