from __future__ import annotations

from dataclasses import dataclass
from math import sqrt
from statistics import mean

from app.models import AgentConfig, Bar
from app.regime import detect_regime
from app.risk import get_horizon_profile, get_risk_profile
from app.strategies import build_signals, ensemble_score


@dataclass
class BacktestTrade:
    symbol: str
    side: str
    timestamp: str
    price: float
    qty: float
    notional: float
    realized_pnl: float
    reason: str
    hold_days: int = 0


def run_symbol_backtest(
    symbol: str,
    bars: list[Bar],
    config: AgentConfig,
    starting_cash: float = 100000.0,
    slippage_bps: float = 5.0,
) -> dict:
    clean_bars = [bar for bar in bars if bar.close > 0]
    if len(clean_bars) < 70:
        return _empty_result(symbol, "Need at least 70 historical closes for a useful backtest.")

    risk = get_risk_profile(config.risk_level)
    horizon = get_horizon_profile(config.trading_horizon)
    buy_threshold = max(0.02, risk.buy_threshold + horizon.buy_threshold_adjustment)
    sell_threshold = min(-0.02, risk.sell_threshold + horizon.sell_threshold_adjustment)
    max_symbol_weight = min(risk.max_symbol_allocation, risk.max_symbol_allocation * horizon.position_scale)
    take_profit = risk.take_profit * horizon.take_profit_multiplier
    stop_loss = risk.stop_loss * horizon.stop_loss_multiplier
    trailing_stop = risk.trailing_stop * horizon.trailing_stop_multiplier
    required_confirmations = 2 if config.trading_horizon in {"frequent", "short"} else 3
    slip = slippage_bps / 10000

    cash = starting_cash
    qty = 0.0
    avg_cost = 0.0
    highest_price = 0.0
    entry_index = 0
    trades: list[BacktestTrade] = []
    equity_curve: list[dict] = []

    for index in range(60, len(clean_bars)):
        bar = clean_bars[index]
        price = bar.close
        closes = [item.close for item in clean_bars[: index + 1]]
        regime = detect_regime(closes)
        signals = build_signals(closes, [])
        score = ensemble_score(signals, config.strategy_preset)
        positive = sum(1 for signal in signals if signal.name != "News sentiment" and signal.score >= 0.12)
        negative = sum(1 for signal in signals if signal.name != "News sentiment" and signal.score <= -0.12)
        equity = cash + qty * price
        current_weight = ((qty * price) / equity) if equity else 0.0

        if qty > 0:
            highest_price = max(highest_price, price)
            pnl_percent = (price / avg_cost) - 1 if avg_cost else 0.0
            drawdown = (price / highest_price) - 1 if highest_price else 0.0
            should_exit = False
            reason = ""
            if pnl_percent <= -stop_loss:
                should_exit = True
                reason = f"stop loss {pnl_percent:.2%}"
            elif pnl_percent > 0 and drawdown <= -trailing_stop:
                should_exit = True
                reason = f"trailing stop {drawdown:.2%}"
            elif pnl_percent >= take_profit:
                should_exit = True
                reason = f"profit target {pnl_percent:.2%}"
            elif score <= sell_threshold and (pnl_percent >= 0 or negative >= 4):
                should_exit = True
                reason = f"signal exit score {score:.2f}"

            if should_exit:
                fill = price * (1 - slip)
                notional = qty * fill
                realized = (fill - avg_cost) * qty
                cash += notional
                trades.append(
                    BacktestTrade(
                        symbol=symbol,
                        side="sell",
                        timestamp=bar.timestamp,
                        price=round(fill, 4),
                        qty=round(qty, 6),
                        notional=round(notional, 2),
                        realized_pnl=round(realized, 2),
                        reason=reason,
                        hold_days=max(1, index - entry_index),
                    )
                )
                qty = 0.0
                avg_cost = 0.0
                highest_price = 0.0

        if qty <= 0:
            confirmation_bonus = int(regime["confirmation_bonus"])
            if config.trading_horizon == "frequent" and config.risk_level == "high" and regime["name"] == "choppy":
                confirmation_bonus = 0
            confirmations_needed = required_confirmations + confirmation_bonus
            if (
                config.trading_horizon == "frequent"
                and config.risk_level == "high"
                and regime["name"] not in {"downtrend", "high_volatility"}
                and score >= buy_threshold * 2
            ):
                confirmations_needed = min(confirmations_needed, 1)
            if score >= buy_threshold and positive >= confirmations_needed and regime["name"] != "downtrend":
                confidence_floor = 0.25
                if config.trading_horizon == "frequent":
                    confidence_floor = 0.35
                if config.trading_horizon == "frequent" and config.risk_level == "high":
                    confidence_floor = 0.55
                confidence = min(1.0, max(confidence_floor, abs(score)))
                target_weight = max_symbol_weight * confidence * float(regime["risk_multiplier"])
                target_value = min(cash, equity * target_weight)
                if target_value >= config.min_trade_value:
                    fill = price * (1 + slip)
                    qty = target_value / fill
                    cash -= target_value
                    avg_cost = fill
                    highest_price = fill
                    entry_index = index
                    trades.append(
                        BacktestTrade(
                            symbol=symbol,
                            side="buy",
                            timestamp=bar.timestamp,
                            price=round(fill, 4),
                            qty=round(qty, 6),
                            notional=round(target_value, 2),
                            realized_pnl=0.0,
                            reason=f"score {score:.2f}, {positive}/{confirmations_needed} confirmations, {regime['label']}",
                        )
                    )

        equity_curve.append(
            {
                "timestamp": bar.timestamp,
                "equity": round(cash + qty * price, 2),
                "cash": round(cash, 2),
                "position_value": round(qty * price, 2),
            }
        )

    final_price = clean_bars[-1].close
    ending_equity = cash + qty * final_price
    metrics = _metrics(equity_curve, trades, starting_cash)
    metrics["ending_equity"] = round(ending_equity, 2)
    metrics["total_return"] = round((ending_equity / starting_cash) - 1, 4)
    metrics["open_position_value"] = round(qty * final_price, 2)
    return {
        "symbol": symbol,
        "status": "ok",
        "regime": detect_regime([bar.close for bar in clean_bars]),
        "metrics": metrics,
        "trades": [trade.__dict__ for trade in trades[-40:]],
        "equity_curve": equity_curve[-220:],
    }


def run_walk_forward(symbol: str, bars: list[Bar], config: AgentConfig) -> dict:
    clean_bars = [bar for bar in bars if bar.close > 0]
    if len(clean_bars) < 120:
        return {"symbol": symbol, "status": "insufficient_history", "segments": []}

    train_window = 100
    test_window = 40
    segments = []
    cursor = train_window
    while cursor + test_window <= len(clean_bars):
        test_bars = clean_bars[cursor - 60 : cursor + test_window]
        result = run_symbol_backtest(symbol, test_bars, config, starting_cash=25000.0)
        metrics = result.get("metrics", {})
        segments.append(
            {
                "start": clean_bars[cursor].timestamp,
                "end": clean_bars[cursor + test_window - 1].timestamp,
                "return": metrics.get("total_return", 0.0),
                "sharpe": metrics.get("sharpe", 0.0),
                "max_drawdown": metrics.get("max_drawdown", 0.0),
                "trades": metrics.get("trades", 0),
            }
        )
        cursor += test_window

    returns = [float(segment["return"]) for segment in segments]
    sharpes = [float(segment["sharpe"]) for segment in segments]
    drawdowns = [float(segment["max_drawdown"]) for segment in segments]
    return {
        "symbol": symbol,
        "status": "ok",
        "segments": segments,
        "summary": {
            "segments": len(segments),
            "average_return": round(mean(returns), 4) if returns else 0.0,
            "positive_segments": sum(1 for value in returns if value > 0),
            "average_sharpe": round(mean(sharpes), 2) if sharpes else 0.0,
            "worst_drawdown": round(min(drawdowns), 4) if drawdowns else 0.0,
        },
    }


def summarize_portfolio_backtests(results: list[dict], walk_forward: list[dict]) -> dict:
    good = [result for result in results if result.get("status") == "ok"]
    if not good:
        return {
            "symbols": 0,
            "average_return": 0.0,
            "average_sharpe": 0.0,
            "average_win_rate": 0.0,
            "worst_drawdown": 0.0,
            "best_symbols": [],
        }
    ranked = sorted(
        good,
        key=lambda item: (
            item["metrics"].get("sharpe", 0.0),
            item["metrics"].get("total_return", 0.0),
            -abs(item["metrics"].get("max_drawdown", 0.0)),
        ),
        reverse=True,
    )
    return {
        "symbols": len(good),
        "average_return": round(mean(float(item["metrics"].get("total_return", 0.0)) for item in good), 4),
        "average_sharpe": round(mean(float(item["metrics"].get("sharpe", 0.0)) for item in good), 2),
        "average_win_rate": round(mean(float(item["metrics"].get("win_rate", 0.0)) for item in good), 4),
        "worst_drawdown": round(min(float(item["metrics"].get("max_drawdown", 0.0)) for item in good), 4),
        "best_symbols": [item["symbol"] for item in ranked[:5]],
        "walk_forward_passes": sum(
            1
            for item in walk_forward
            if item.get("summary", {}).get("average_return", 0.0) > 0
            and item.get("summary", {}).get("worst_drawdown", 0.0) > -0.12
        ),
    }


def _metrics(equity_curve: list[dict], trades: list[BacktestTrade], starting_cash: float) -> dict:
    sells = [trade for trade in trades if trade.side == "sell"]
    wins = [trade for trade in sells if trade.realized_pnl > 0]
    hold_days = [trade.hold_days for trade in sells if trade.hold_days > 0]
    returns = []
    for previous, current in zip(equity_curve, equity_curve[1:]):
        previous_equity = float(previous["equity"])
        if previous_equity:
            returns.append((float(current["equity"]) / previous_equity) - 1)
    return {
        "trades": len(trades),
        "closed_trades": len(sells),
        "win_rate": round(len(wins) / len(sells), 4) if sells else 0.0,
        "realized_pnl": round(sum(trade.realized_pnl for trade in sells), 2),
        "sharpe": _sharpe(returns),
        "max_drawdown": _max_drawdown([float(item["equity"]) for item in equity_curve]),
        "average_hold_days": round(mean(hold_days), 1) if hold_days else 0.0,
        "turnover": round(sum(trade.notional for trade in trades) / starting_cash, 3),
        "slippage_bps": 5.0,
    }


def _sharpe(period_returns: list[float]) -> float:
    if len(period_returns) < 2:
        return 0.0
    average = mean(period_returns)
    variance = sum((value - average) ** 2 for value in period_returns) / (len(period_returns) - 1)
    deviation = sqrt(variance)
    if deviation == 0:
        return 0.0
    return round((average / deviation) * sqrt(252), 2)


def _max_drawdown(equity_values: list[float]) -> float:
    if not equity_values:
        return 0.0
    peak = equity_values[0]
    worst = 0.0
    for value in equity_values:
        peak = max(peak, value)
        if peak:
            worst = min(worst, (value / peak) - 1)
    return round(worst, 4)


def _empty_result(symbol: str, reason: str) -> dict:
    return {
        "symbol": symbol,
        "status": "insufficient_history",
        "reason": reason,
        "regime": {"name": "unknown", "label": "Unknown", "detail": reason},
        "metrics": {
            "trades": 0,
            "closed_trades": 0,
            "win_rate": 0.0,
            "realized_pnl": 0.0,
            "sharpe": 0.0,
            "max_drawdown": 0.0,
            "average_hold_days": 0.0,
            "turnover": 0.0,
            "slippage_bps": 5.0,
            "ending_equity": 0.0,
            "total_return": 0.0,
        },
        "trades": [],
        "equity_curve": [],
    }
