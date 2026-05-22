from app.broker import PaperBroker
from app.backtesting import run_symbol_backtest
from app.agent import TradingAgent
from app.models import AgentConfig, Bar, NewsItem, Quote
from app.regime import detect_regime
from app.risk import target_allocation
from app.strategies import build_signals, ensemble_score


def test_strategy_ensemble_returns_bounded_score() -> None:
    closes = [100 + index for index in range(60)]
    news = [NewsItem(title="Company beats expectations as growth remains strong")]

    signals = build_signals(closes, news)
    score = ensemble_score(signals)

    assert len(signals) == 8
    assert -1 <= score <= 1


def test_risk_target_allocation_caps_position() -> None:
    target = target_allocation(score=0.9, risk_name="low", current_weight=0.0, stop_hit=False)

    assert 0 < target <= 0.08


def test_paper_broker_buy_sell_accounting() -> None:
    state = {"cash": 1000.0, "positions": {}, "orders": [], "initial_cash": 1000.0}
    broker = PaperBroker()

    buy = broker.execute_order(state, "SPY", "buy", qty=2, price=100, reason="test buy")
    sell = broker.execute_order(state, "SPY", "sell", qty=1, price=110, reason="test sell")
    broker.mark_to_market(
        state,
        {"SPY": Quote(symbol="SPY", price=120, timestamp="2026-01-01T00:00:00+00:00")},
    )

    assert buy is not None
    assert sell is not None
    assert state["cash"] == 910.0
    assert state["positions"]["SPY"]["qty"] == 1
    assert state["positions"]["SPY"]["realized_pnl"] == 10.0
    assert state["realized_pnl"] == 10.0
    assert state["realized_by_symbol"]["SPY"] == 10.0
    assert state["equity"] == 1030.0


def test_regime_and_backtest_metrics_are_available() -> None:
    bars = [
        Bar(timestamp=f"2026-01-{(index % 28) + 1:02d}", close=100 + index * 0.4)
        for index in range(140)
    ]
    config = AgentConfig(
        watchlist=["TEST"],
        risk_level="medium",
        trading_horizon="short",
        strategy_preset="trend",
        min_trade_value=10,
    )

    regime = detect_regime([bar.close for bar in bars])
    result = run_symbol_backtest("TEST", bars, config)

    assert regime["name"] in {"uptrend", "mixed", "high_volatility", "choppy"}
    assert result["status"] == "ok"
    assert "sharpe" in result["metrics"]
    assert "max_drawdown" in result["metrics"]
    assert "turnover" in result["metrics"]


def test_high_risk_frequent_choppy_mode_can_enter_with_two_confirmations() -> None:
    agent = TradingAgent(market_data=None, news_provider=None, broker=PaperBroker())
    config = AgentConfig(risk_level="high", trading_horizon="frequent", strategy_preset="balanced")
    quote = Quote(symbol="TSLA", price=425.0, timestamp="2026-05-22T15:30:00+00:00")
    regime = {
        "name": "choppy",
        "label": "Choppy range",
        "risk_multiplier": 0.80,
        "confirmation_bonus": 1,
    }

    action, target_weight, reason = agent._policy_decision(
        config=config,
        score=0.05,
        quote=quote,
        position={},
        state={"positions": {}, "cash": 100000.0},
        current_weight=0.0,
        gross_exposure=0.0,
        equity=100000.0,
        open_positions=0,
        symbol="TSLA",
        positive_confirmations=2,
        negative_confirmations=0,
        regime=regime,
    )

    assert action == "buy"
    assert target_weight > 0.07
    assert "Choppy range" in reason


def test_high_risk_frequent_allows_strong_one_confirmation_scalp() -> None:
    agent = TradingAgent(market_data=None, news_provider=None, broker=PaperBroker())
    config = AgentConfig(risk_level="high", trading_horizon="frequent", strategy_preset="balanced")
    quote = Quote(symbol="XOM", price=155.0, timestamp="2026-05-22T15:30:00+00:00")
    regime = {
        "name": "mixed",
        "label": "Mixed",
        "risk_multiplier": 0.90,
        "confirmation_bonus": 0,
    }

    action, target_weight, _reason = agent._policy_decision(
        config=config,
        score=0.09,
        quote=quote,
        position={},
        state={"positions": {}, "cash": 100000.0},
        current_weight=0.0,
        gross_exposure=0.0,
        equity=100000.0,
        open_positions=0,
        symbol="XOM",
        positive_confirmations=1,
        negative_confirmations=0,
        regime=regime,
    )

    assert action == "buy"
    assert target_weight > 0.08
