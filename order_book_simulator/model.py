"""Orders, trades and validation for the order book simulator.

Prices are Decimal so tick arithmetic is exact. Quantities are whole
shares. Everything here is simulated. Nothing connects to a broker.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum


class Side(Enum):
    BUY = "buy"
    SELL = "sell"

    @property
    def opposite(self) -> "Side":
        return Side.SELL if self is Side.BUY else Side.BUY


class OrderType(Enum):
    LIMIT = "limit"
    MARKET = "market"


class TimeInForce(Enum):
    GTC = "gtc"  # good till cancelled, rests in the book
    IOC = "ioc"  # immediate or cancel, fill what you can now
    FOK = "fok"  # fill or kill, all of it now or none of it


class OrderStatus(Enum):
    OPEN = "open"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


def to_decimal(value, field_name: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field_name} is not a number: {value!r}") from None
    if not result.is_finite():
        raise ValueError(f"{field_name} must be finite, got {value!r}")
    return result


@dataclass
class Order:
    order_id: str
    side: Side
    order_type: OrderType
    quantity: int
    price: Decimal | None = None
    time_in_force: TimeInForce = TimeInForce.GTC
    owner: str = ""
    sequence: int = 0
    filled: int = 0
    status: OrderStatus = OrderStatus.OPEN

    def __post_init__(self) -> None:
        if not str(self.order_id).strip():
            raise ValueError("order_id must not be empty")
        if isinstance(self.quantity, bool) or not isinstance(self.quantity, int):
            raise ValueError(f"quantity must be a whole number, got {self.quantity!r}")
        if self.quantity <= 0:
            raise ValueError(f"quantity must be positive, got {self.quantity}")
        if self.order_type is OrderType.LIMIT:
            if self.price is None:
                raise ValueError("a limit order needs a price")
            self.price = to_decimal(self.price, "price")
            if self.price <= 0:
                raise ValueError(f"price must be positive, got {self.price}")
        elif self.price is not None:
            raise ValueError("a market order must not carry a price")

    @property
    def remaining(self) -> int:
        return self.quantity - self.filled

    @property
    def is_live(self) -> bool:
        return self.status in (OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED)

    def crosses(self, resting_price: Decimal) -> bool:
        """Would this order trade against a resting order at that price?"""
        if self.order_type is OrderType.MARKET:
            return True
        if self.side is Side.BUY:
            return self.price >= resting_price
        return self.price <= resting_price

    def to_dict(self) -> dict:
        return {
            "order_id": self.order_id,
            "side": self.side.value,
            "type": self.order_type.value,
            "price": str(self.price) if self.price is not None else None,
            "quantity": self.quantity,
            "filled": self.filled,
            "remaining": self.remaining,
            "time_in_force": self.time_in_force.value,
            "owner": self.owner,
            "status": self.status.value,
        }


@dataclass
class Trade:
    trade_id: int
    price: Decimal
    quantity: int
    buy_order_id: str
    sell_order_id: str
    aggressor_side: Side
    sequence: int = 0

    @property
    def notional(self) -> Decimal:
        return self.price * self.quantity

    def to_dict(self) -> dict:
        return {
            "trade_id": self.trade_id,
            "price": str(self.price),
            "quantity": self.quantity,
            "notional": str(self.notional),
            "buy_order_id": self.buy_order_id,
            "sell_order_id": self.sell_order_id,
            "aggressor_side": self.aggressor_side.value,
        }


@dataclass
class OrderResult:
    """What happened when one order was submitted."""

    order: Order
    trades: list[Trade] = field(default_factory=list)
    resting: bool = False
    reason: str = ""

    @property
    def filled_quantity(self) -> int:
        return sum(t.quantity for t in self.trades)

    @property
    def average_price(self) -> Decimal | None:
        filled = self.filled_quantity
        if filled == 0:
            return None
        total = sum((t.notional for t in self.trades), Decimal("0"))
        return total / filled


def parse_side(value) -> Side:
    try:
        return Side(str(value).strip().lower())
    except ValueError:
        raise ValueError(f"side must be buy or sell, got {value!r}") from None


def parse_order_type(value) -> OrderType:
    try:
        return OrderType(str(value).strip().lower())
    except ValueError:
        raise ValueError(f"type must be limit or market, got {value!r}") from None


def parse_time_in_force(value) -> TimeInForce:
    if value is None or str(value).strip() == "":
        return TimeInForce.GTC
    try:
        return TimeInForce(str(value).strip().lower())
    except ValueError:
        raise ValueError(f"time_in_force must be gtc, ioc or fok, got {value!r}") from None


def order_from_dict(data: dict) -> Order:
    if not isinstance(data, dict):
        raise ValueError(f"an order must be an object, got {data!r}")
    missing = [key for key in ("order_id", "side", "quantity") if key not in data]
    if missing:
        raise ValueError(f"order is missing {', '.join(missing)}: {data!r}")
    order_type = parse_order_type(data.get("type", "limit"))
    price = data.get("price")
    quantity = data["quantity"]
    if isinstance(quantity, float) and quantity.is_integer():
        quantity = int(quantity)
    return Order(
        order_id=str(data["order_id"]),
        side=parse_side(data["side"]),
        order_type=order_type,
        quantity=quantity,
        price=to_decimal(price, "price") if price is not None else None,
        time_in_force=parse_time_in_force(data.get("time_in_force")),
        owner=str(data.get("owner", "")),
    )
