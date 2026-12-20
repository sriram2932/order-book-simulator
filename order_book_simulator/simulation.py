"""Replay a list of events, or generate a simulated order flow.

The generator is a simple toy. A fair price wanders a little, limit
orders cluster around it, some orders are market orders, and some
resting orders get cancelled. It is there to exercise the book and to
show what spread and depth look like under flow. It is not a model of
any real market.
"""

from __future__ import annotations

import random
from decimal import Decimal

from .book import OrderBook
from .model import Order, OrderType, Side, TimeInForce, order_from_dict


def replay(events: list[dict], symbol: str = "SIM", tick_size="0.01") -> dict:
    """Run submit, cancel and amend events in order and report back."""
    book = OrderBook(symbol=symbol, tick_size=tick_size)
    log: list[dict] = []
    for index, event in enumerate(events, start=1):
        if not isinstance(event, dict):
            raise ValueError(f"event {index} must be an object, got {event!r}")
        action = str(event.get("action", "submit")).strip().lower()
        if action == "submit":
            order = order_from_dict(event)
            result = book.submit(order)
            log.append(
                {
                    "event": index,
                    "action": action,
                    "order_id": order.order_id,
                    "status": order.status.value,
                    "filled": result.filled_quantity,
                    "average_price": (
                        str(result.average_price)
                        if result.average_price is not None
                        else None
                    ),
                    "resting": result.resting,
                    "reason": result.reason,
                    "trades": [t.to_dict() for t in result.trades],
                }
            )
        elif action == "cancel":
            order_id = str(event.get("order_id", ""))
            order = book.cancel(order_id)
            log.append(
                {
                    "event": index,
                    "action": action,
                    "order_id": order_id,
                    "status": order.status.value,
                    "filled": order.filled,
                    "remaining_cancelled": order.remaining,
                }
            )
        elif action == "amend":
            order_id = str(event.get("order_id", ""))
            result = book.amend(
                order_id,
                new_price=event.get("price"),
                new_quantity=event.get("quantity"),
            )
            log.append(
                {
                    "event": index,
                    "action": action,
                    "order_id": order_id,
                    "status": result.order.status.value,
                    "filled": result.filled_quantity,
                    "resting": result.resting,
                    "reason": result.reason,
                    "trades": [t.to_dict() for t in result.trades],
                }
            )
        else:
            raise ValueError(
                f"event {index} has unknown action {action!r}, "
                "use submit, cancel or amend"
            )
    return {"book": book, "log": log}


def simulate(
    steps: int = 500,
    seed: int = 7,
    start_price: str = "10.00",
    tick_size: str = "0.01",
    symbol: str = "SIM",
) -> dict:
    """Generate order flow with a fixed seed so runs are repeatable."""
    if steps <= 0:
        raise ValueError("steps must be positive")
    rng = random.Random(seed)
    tick = Decimal(tick_size)
    fair = Decimal(start_price)
    book = OrderBook(symbol=symbol, tick_size=tick_size)
    spread_samples: list[Decimal] = []
    mid_samples: list[Decimal] = []
    submitted = {"limit": 0, "market": 0, "cancel": 0}
    counter = 0

    for _ in range(steps):
        # The fair price drifts by at most one tick most steps.
        fair += tick * rng.choice([-1, 0, 0, 0, 1])
        if fair < tick * 10:
            fair = tick * 10
        roll = rng.random()
        live = book.open_orders()
        if roll < 0.12 and live:
            victim = rng.choice(live)
            book.cancel(victim.order_id)
            submitted["cancel"] += 1
        elif roll < 0.30:
            counter += 1
            side = rng.choice([Side.BUY, Side.SELL])
            book.submit(
                Order(
                    order_id=f"S{counter}",
                    side=side,
                    order_type=OrderType.MARKET,
                    quantity=rng.choice([100, 200, 300, 500, 800]),
                    owner="sim",
                )
            )
            submitted["market"] += 1
        else:
            counter += 1
            side = rng.choice([Side.BUY, Side.SELL])
            offset = rng.choice([1, 1, 2, 2, 3, 4, 6, 8])
            price = fair - tick * offset if side is Side.BUY else fair + tick * offset
            if price <= 0:
                continue
            tif = TimeInForce.IOC if rng.random() < 0.05 else TimeInForce.GTC
            book.submit(
                Order(
                    order_id=f"S{counter}",
                    side=side,
                    order_type=OrderType.LIMIT,
                    quantity=rng.choice([100, 200, 300, 500, 1000]),
                    price=price,
                    time_in_force=tif,
                    owner="sim",
                )
            )
            submitted["limit"] += 1
        spread = book.spread()
        if spread is not None:
            spread_samples.append(spread)
        mid = book.mid_price()
        if mid is not None:
            mid_samples.append(mid)

    def average(values: list[Decimal]) -> Decimal | None:
        if not values:
            return None
        return sum(values, Decimal("0")) / len(values)

    return {
        "book": book,
        "steps": steps,
        "seed": seed,
        "submitted": submitted,
        "trades": len(book.trades),
        "volume": book.total_volume(),
        "vwap": book.vwap(),
        "average_spread": average(spread_samples),
        "average_mid": average(mid_samples),
        "final_fair_price": fair,
        "spread_samples": len(spread_samples),
    }
