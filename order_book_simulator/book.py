"""A price time priority limit order book.

The rules are the ones real exchanges use, kept small:

- Best price first. At the same price, the order that arrived first
  fills first.
- A trade prints at the resting order's price, not the incoming one.
  So a buyer willing to pay more still gets the cheaper resting price.
- Market orders take whatever is there and never rest.
- IOC fills what it can now and cancels the rest.
- FOK fills in full now or not at all.
- Cancelling removes a resting order. Amending the price, or raising
  the quantity, sends the order to the back of its queue. Cutting the
  quantity keeps its place, which is how most venues treat it.
"""

from __future__ import annotations

from collections import deque
from decimal import Decimal

from .model import (
    Order,
    OrderResult,
    OrderStatus,
    OrderType,
    Side,
    TimeInForce,
    Trade,
    to_decimal,
)


class OrderBook:
    def __init__(self, symbol: str = "SIM", tick_size="0.01"):
        self.symbol = symbol
        self.tick_size = to_decimal(tick_size, "tick_size")
        if self.tick_size <= 0:
            raise ValueError("tick_size must be positive")
        # price -> queue of orders, oldest first
        self._bids: dict[Decimal, deque[Order]] = {}
        self._asks: dict[Decimal, deque[Order]] = {}
        self._live: dict[str, Order] = {}
        self._seen_ids: set[str] = set()
        self.trades: list[Trade] = []
        self._sequence = 0
        self._trade_sequence = 0
        self.last_trade_price: Decimal | None = None

    # -- basic views -----------------------------------------------------

    def _side_book(self, side: Side) -> dict[Decimal, deque[Order]]:
        return self._bids if side is Side.BUY else self._asks

    def best_bid(self) -> Decimal | None:
        return max(self._bids) if self._bids else None

    def best_ask(self) -> Decimal | None:
        return min(self._asks) if self._asks else None

    def spread(self) -> Decimal | None:
        bid, ask = self.best_bid(), self.best_ask()
        if bid is None or ask is None:
            return None
        return ask - bid

    def mid_price(self) -> Decimal | None:
        bid, ask = self.best_bid(), self.best_ask()
        if bid is None or ask is None:
            return None
        return (bid + ask) / 2

    def spread_bps(self) -> Decimal | None:
        spread, mid = self.spread(), self.mid_price()
        if spread is None or not mid:
            return None
        return spread / mid * Decimal("10000")

    def depth(self, side: Side, levels: int = 10) -> list[dict]:
        """Aggregated quantity per price level, best first."""
        book = self._side_book(side)
        prices = sorted(book, reverse=(side is Side.BUY))[:levels]
        rows = []
        cumulative = 0
        for price in prices:
            queue = book[price]
            quantity = sum(o.remaining for o in queue)
            cumulative += quantity
            rows.append(
                {
                    "price": price,
                    "quantity": quantity,
                    "orders": len(queue),
                    "cumulative": cumulative,
                }
            )
        return rows

    def imbalance(self, levels: int = 5) -> Decimal | None:
        """Bid share of resting quantity near the top. 0.5 is balanced."""
        bid_qty = sum(row["quantity"] for row in self.depth(Side.BUY, levels))
        ask_qty = sum(row["quantity"] for row in self.depth(Side.SELL, levels))
        total = bid_qty + ask_qty
        if total == 0:
            return None
        return Decimal(bid_qty) / Decimal(total)

    def open_orders(self) -> list[Order]:
        return sorted(self._live.values(), key=lambda o: o.sequence)

    def get_order(self, order_id: str) -> Order | None:
        return self._live.get(order_id)

    def vwap(self) -> Decimal | None:
        """Volume weighted average price of every trade so far."""
        volume = sum(t.quantity for t in self.trades)
        if volume == 0:
            return None
        total = sum((t.notional for t in self.trades), Decimal("0"))
        return total / volume

    def total_volume(self) -> int:
        return sum(t.quantity for t in self.trades)

    # -- validation ------------------------------------------------------

    def _check_tick(self, price: Decimal) -> None:
        remainder = price % self.tick_size
        if remainder != 0:
            raise ValueError(
                f"price {price} is not a multiple of the tick size {self.tick_size}"
            )

    # -- matching --------------------------------------------------------

    def submit(self, order: Order) -> OrderResult:
        if order.order_id in self._seen_ids:
            raise ValueError(f"duplicate order_id {order.order_id!r}")
        if order.order_type is OrderType.LIMIT:
            self._check_tick(order.price)
        self._seen_ids.add(order.order_id)
        self._sequence += 1
        order.sequence = self._sequence

        if order.time_in_force is TimeInForce.FOK:
            available = self._fillable(order)
            if available < order.quantity:
                order.status = OrderStatus.CANCELLED
                return OrderResult(
                    order=order,
                    reason=(
                        f"fill or kill: only {available} of {order.quantity} "
                        "available at acceptable prices, nothing traded"
                    ),
                )

        trades = self._match(order)

        resting = False
        reason = ""
        if order.remaining == 0:
            order.status = OrderStatus.FILLED
        elif order.order_type is OrderType.MARKET:
            order.status = OrderStatus.CANCELLED
            reason = "market order remainder cancelled, the book ran out"
        elif order.time_in_force is TimeInForce.IOC:
            order.status = OrderStatus.CANCELLED
            reason = "immediate or cancel remainder cancelled"
        else:
            order.status = (
                OrderStatus.PARTIALLY_FILLED if order.filled else OrderStatus.OPEN
            )
            self._rest(order)
            resting = True
        return OrderResult(order=order, trades=trades, resting=resting, reason=reason)

    def _fillable(self, order: Order) -> int:
        """How much could fill right now at prices the order accepts."""
        book = self._side_book(order.side.opposite)
        prices = sorted(book, reverse=(order.side is Side.SELL))
        total = 0
        for price in prices:
            if not order.crosses(price):
                break
            total += sum(o.remaining for o in book[price])
            if total >= order.quantity:
                break
        return total

    def _match(self, incoming: Order) -> list[Trade]:
        trades: list[Trade] = []
        book = self._side_book(incoming.side.opposite)
        while incoming.remaining > 0 and book:
            best = min(book) if incoming.side is Side.BUY else max(book)
            if not incoming.crosses(best):
                break
            queue = book[best]
            resting = queue[0]
            quantity = min(incoming.remaining, resting.remaining)
            self._trade_sequence += 1
            trade = Trade(
                trade_id=self._trade_sequence,
                price=best,
                quantity=quantity,
                buy_order_id=(
                    incoming.order_id if incoming.side is Side.BUY else resting.order_id
                ),
                sell_order_id=(
                    resting.order_id if incoming.side is Side.BUY else incoming.order_id
                ),
                aggressor_side=incoming.side,
                sequence=self._sequence,
            )
            trades.append(trade)
            self.trades.append(trade)
            self.last_trade_price = best
            incoming.filled += quantity
            resting.filled += quantity
            if resting.remaining == 0:
                resting.status = OrderStatus.FILLED
                queue.popleft()
                self._live.pop(resting.order_id, None)
                if not queue:
                    del book[best]
            else:
                resting.status = OrderStatus.PARTIALLY_FILLED
        return trades

    def _rest(self, order: Order) -> None:
        book = self._side_book(order.side)
        book.setdefault(order.price, deque()).append(order)
        self._live[order.order_id] = order

    def _remove(self, order: Order) -> None:
        book = self._side_book(order.side)
        queue = book.get(order.price)
        if queue is not None:
            try:
                queue.remove(order)
            except ValueError:
                pass
            if not queue:
                del book[order.price]
        self._live.pop(order.order_id, None)

    # -- cancel and amend --------------------------------------------------

    def cancel(self, order_id: str) -> Order:
        order = self._live.get(order_id)
        if order is None:
            raise ValueError(f"no live order with id {order_id!r}")
        self._remove(order)
        order.status = OrderStatus.CANCELLED
        return order

    def amend(
        self,
        order_id: str,
        new_price=None,
        new_quantity: int | None = None,
    ) -> OrderResult:
        """Change a resting order.

        A new price, or a bigger quantity, loses queue priority and the
        order is resubmitted, so it can trade straight away if the new
        price crosses. Cutting the quantity keeps the queue place.
        """
        order = self._live.get(order_id)
        if order is None:
            raise ValueError(f"no live order with id {order_id!r}")
        price = order.price if new_price is None else to_decimal(new_price, "price")
        if price <= 0:
            raise ValueError(f"price must be positive, got {price}")
        self._check_tick(price)
        quantity = order.quantity if new_quantity is None else new_quantity
        if isinstance(quantity, bool) or not isinstance(quantity, int):
            raise ValueError(f"quantity must be a whole number, got {quantity!r}")
        if quantity <= order.filled:
            raise ValueError(
                f"new quantity {quantity} must exceed the {order.filled} already filled"
            )
        if price == order.price and quantity <= order.quantity:
            order.quantity = quantity
            return OrderResult(order=order, resting=True, reason="quantity cut, queue place kept")
        filled = order.filled
        self._remove(order)
        order.price = price
        order.quantity = quantity
        order.filled = filled
        order.status = OrderStatus.OPEN
        self._sequence += 1
        order.sequence = self._sequence
        trades = self._match(order)
        if order.remaining == 0:
            order.status = OrderStatus.FILLED
            return OrderResult(order=order, trades=trades, reason="amended order filled")
        order.status = OrderStatus.PARTIALLY_FILLED if order.filled else OrderStatus.OPEN
        self._rest(order)
        return OrderResult(order=order, trades=trades, resting=True, reason="amended, back of the queue")

    # -- what would it cost ----------------------------------------------

    def quote(self, side: Side, quantity: int) -> dict:
        """Walk the book without trading. What would this order pay?

        Slippage is measured against the mid price, in basis points.
        Positive slippage means you pay up (buy) or give up (sell).
        """
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
            raise ValueError(f"quantity must be a positive whole number, got {quantity!r}")
        book = self._side_book(side.opposite)
        prices = sorted(book, reverse=(side is Side.SELL))
        remaining = quantity
        filled = 0
        total = Decimal("0")
        worst = None
        levels_used = 0
        for price in prices:
            if remaining == 0:
                break
            available = sum(o.remaining for o in book[price])
            take = min(available, remaining)
            total += price * take
            filled += take
            remaining -= take
            worst = price
            levels_used += 1
        average = total / filled if filled else None
        mid = self.mid_price()
        slippage_bps = None
        if average is not None and mid:
            if side is Side.BUY:
                slippage_bps = (average - mid) / mid * Decimal("10000")
            else:
                slippage_bps = (mid - average) / mid * Decimal("10000")
        return {
            "side": side.value,
            "requested": quantity,
            "fillable": filled,
            "unfilled": remaining,
            "average_price": average,
            "worst_price": worst,
            "total": total if filled else None,
            "levels_used": levels_used,
            "mid_price": mid,
            "slippage_bps": slippage_bps,
        }

    def snapshot(self, levels: int = 10) -> dict:
        return {
            "symbol": self.symbol,
            "tick_size": str(self.tick_size),
            "best_bid": str(self.best_bid()) if self.best_bid() is not None else None,
            "best_ask": str(self.best_ask()) if self.best_ask() is not None else None,
            "spread": str(self.spread()) if self.spread() is not None else None,
            "mid_price": str(self.mid_price()) if self.mid_price() is not None else None,
            "last_trade_price": (
                str(self.last_trade_price) if self.last_trade_price is not None else None
            ),
            "bids": [
                {**row, "price": str(row["price"])} for row in self.depth(Side.BUY, levels)
            ],
            "asks": [
                {**row, "price": str(row["price"])} for row in self.depth(Side.SELL, levels)
            ],
            "open_orders": len(self._live),
            "trades": len(self.trades),
            "volume": self.total_volume(),
        }
