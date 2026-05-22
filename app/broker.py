from datetime import UTC, datetime

from app.models import Order, Quote


class PaperBroker:
    def mark_to_market(self, state: dict, quotes: dict[str, Quote]) -> dict:
        equity = float(state.get("cash", 0.0))
        unrealized_pnl = 0.0
        for symbol, position in state.get("positions", {}).items():
            quote = quotes.get(symbol)
            qty = float(position.get("qty", 0.0))
            price = float(quote.price if quote else position.get("market_price", position.get("avg_cost", 0.0)))
            market_value = qty * price
            position["market_price"] = price
            position["market_value"] = market_value
            position["unrealized_pnl"] = (price - float(position.get("avg_cost", 0.0))) * qty
            position["highest_price"] = max(float(position.get("highest_price", price)), price)
            unrealized_pnl += float(position["unrealized_pnl"])
            equity += market_value

        for position in state.get("positions", {}).values():
            position["weight"] = (float(position.get("market_value", 0.0)) / equity) if equity else 0.0

        state["equity"] = equity
        state["unrealized_pnl"] = unrealized_pnl
        state["realized_pnl"] = float(state.get("realized_pnl", 0.0))
        state["total_pnl"] = equity - float(state.get("initial_cash", 0.0))
        return state

    def execute_order(self, state: dict, symbol: str, side: str, qty: float, price: float, reason: str) -> Order | None:
        if qty <= 0 or price <= 0:
            return None
        positions = state.setdefault("positions", {})
        position = positions.setdefault(
            symbol,
            {
                "symbol": symbol,
                "qty": 0.0,
                "avg_cost": 0.0,
                "market_price": price,
                "market_value": 0.0,
                "unrealized_pnl": 0.0,
                "realized_pnl": 0.0,
                "weight": 0.0,
                "opened_at": datetime.now(UTC).isoformat(),
                "last_trade_at": None,
                "highest_price": price,
            },
        )
        cash = float(state.get("cash", 0.0))
        current_qty = float(position.get("qty", 0.0))
        notional = qty * price

        if side == "buy":
            affordable_qty = cash / price
            qty = min(qty, affordable_qty)
            if qty <= 0:
                return None
            notional = qty * price
            new_qty = current_qty + qty
            old_cost = current_qty * float(position.get("avg_cost", 0.0))
            position["avg_cost"] = (old_cost + notional) / new_qty
            position["qty"] = new_qty
            position["last_trade_at"] = datetime.now(UTC).isoformat()
            position["highest_price"] = max(float(position.get("highest_price", price)), price)
            state["cash"] = cash - notional
        elif side == "sell":
            qty = min(qty, current_qty)
            if qty <= 0:
                return None
            notional = qty * price
            avg_cost = float(position.get("avg_cost", 0.0))
            realized_delta = (price - avg_cost) * qty
            position["qty"] = current_qty - qty
            position["realized_pnl"] = float(position.get("realized_pnl", 0.0)) + realized_delta
            position["last_trade_at"] = datetime.now(UTC).isoformat()
            state["realized_pnl"] = float(state.get("realized_pnl", 0.0)) + realized_delta
            realized_by_symbol = state.setdefault("realized_by_symbol", {})
            realized_by_symbol[symbol] = float(realized_by_symbol.get(symbol, 0.0)) + realized_delta
            state["cash"] = cash + notional
            if position["qty"] <= 0.000001:
                positions.pop(symbol, None)
        else:
            return None

        order = Order(
            timestamp=datetime.now(UTC).isoformat(),
            symbol=symbol,
            side=side,
            qty=round(qty, 6),
            price=round(price, 4),
            notional=round(notional, 2),
            reason=reason,
        )
        order_payload = order.model_dump()
        if side == "sell":
            order_payload["realized_pnl"] = round(realized_delta, 2)
        else:
            order_payload["realized_pnl"] = 0.0
        state.setdefault("last_trade_by_symbol", {})[symbol] = order.timestamp
        state.setdefault("orders", []).insert(0, order_payload)
        state["orders"] = state["orders"][:100]
        return order
