"""Plain text, Markdown, CSV and JSON reports."""

from __future__ import annotations

import csv
import io
import json
from decimal import Decimal

from .book import OrderBook
from .model import Side


def money(value) -> str:
    if value is None:
        return "-"
    return f"{Decimal(value):,.2f}"


def price_text(value) -> str:
    if value is None:
        return "-"
    return f"{Decimal(value):,.4f}".rstrip("0").rstrip(".") if "." in f"{value}" else str(value)


def _fmt(value, places=2) -> str:
    if value is None:
        return "-"
    return f"{Decimal(value):,.{places}f}"


def book_text(book: OrderBook, levels: int = 10) -> str:
    lines = [f"Order book: {book.symbol} (tick {book.tick_size})", ""]
    lines.append(f"Best bid {_fmt(book.best_bid())}   Best ask {_fmt(book.best_ask())}")
    lines.append(
        f"Spread {_fmt(book.spread())} ({_fmt(book.spread_bps(), 1)} bps)   "
        f"Mid {_fmt(book.mid_price(), 4)}   Last trade {_fmt(book.last_trade_price)}"
    )
    imbalance = book.imbalance()
    if imbalance is not None:
        lines.append(
            f"Depth imbalance (top 5 levels): {imbalance * 100:.1f}% bid side"
        )
    lines.append("")
    lines.append(f"{'Ask price':>10} {'Qty':>10} {'Orders':>7} {'Cumulative':>11}")
    for row in reversed(book.depth(Side.SELL, levels)):
        lines.append(
            f"{_fmt(row['price']):>10} {row['quantity']:>10,} "
            f"{row['orders']:>7} {row['cumulative']:>11,}"
        )
    lines.append(f"{'Bid price':>10} {'Qty':>10} {'Orders':>7} {'Cumulative':>11}")
    for row in book.depth(Side.BUY, levels):
        lines.append(
            f"{_fmt(row['price']):>10} {row['quantity']:>10,} "
            f"{row['orders']:>7} {row['cumulative']:>11,}"
        )
    lines.append("")
    lines.append(
        f"Open orders {len(book.open_orders())}   Trades {len(book.trades)}   "
        f"Volume {book.total_volume():,}   VWAP {_fmt(book.vwap(), 4)}"
    )
    return "\n".join(lines) + "\n"


def book_markdown(book: OrderBook, levels: int = 10) -> str:
    lines = [f"# Order book: {book.symbol}", ""]
    lines.append(f"- Best bid: {_fmt(book.best_bid())}")
    lines.append(f"- Best ask: {_fmt(book.best_ask())}")
    lines.append(f"- Spread: {_fmt(book.spread())} ({_fmt(book.spread_bps(), 1)} bps)")
    lines.append(f"- Mid price: {_fmt(book.mid_price(), 4)}")
    lines.append(f"- Last trade: {_fmt(book.last_trade_price)}")
    lines.append(f"- Trades: {len(book.trades)}, volume {book.total_volume():,}")
    lines.append(f"- VWAP: {_fmt(book.vwap(), 4)}")
    lines.append("")
    lines.append("## Asks")
    lines.append("")
    lines.append("| Price | Quantity | Orders | Cumulative |")
    lines.append("| ---: | ---: | ---: | ---: |")
    for row in reversed(book.depth(Side.SELL, levels)):
        lines.append(
            f"| {_fmt(row['price'])} | {row['quantity']:,} | "
            f"{row['orders']} | {row['cumulative']:,} |"
        )
    lines.append("")
    lines.append("## Bids")
    lines.append("")
    lines.append("| Price | Quantity | Orders | Cumulative |")
    lines.append("| ---: | ---: | ---: | ---: |")
    for row in book.depth(Side.BUY, levels):
        lines.append(
            f"| {_fmt(row['price'])} | {row['quantity']:,} | "
            f"{row['orders']} | {row['cumulative']:,} |"
        )
    lines.append("")
    lines.append("Simulated book. Sample data only, no live market, no advice.")
    return "\n".join(lines) + "\n"


def trades_text(book: OrderBook) -> str:
    if not book.trades:
        return "No trades.\n"
    lines = [f"{'Trade':>6} {'Price':>10} {'Qty':>10} {'Notional':>14}  Aggressor  Buy order  Sell order"]
    for trade in book.trades:
        lines.append(
            f"{trade.trade_id:>6} {_fmt(trade.price):>10} {trade.quantity:>10,} "
            f"{money(trade.notional):>14}  {trade.aggressor_side.value:<9}  "
            f"{trade.buy_order_id}  {trade.sell_order_id}"
        )
    lines.append("")
    lines.append(
        f"{len(book.trades)} trades, volume {book.total_volume():,}, "
        f"VWAP {_fmt(book.vwap(), 4)}"
    )
    return "\n".join(lines) + "\n"


def trades_csv(book: OrderBook) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["trade_id", "price", "quantity", "notional", "aggressor_side",
         "buy_order_id", "sell_order_id"]
    )
    for trade in book.trades:
        writer.writerow(
            [trade.trade_id, trade.price, trade.quantity, trade.notional,
             trade.aggressor_side.value, trade.buy_order_id, trade.sell_order_id]
        )
    return buffer.getvalue()


def quote_text(quote: dict) -> str:
    lines = [
        f"Quote: {quote['side']} {quote['requested']:,}",
        f"Fillable now: {quote['fillable']:,} "
        f"(unfilled {quote['unfilled']:,}, levels used {quote['levels_used']})",
        f"Average price: {_fmt(quote['average_price'], 4)}",
        f"Worst price: {_fmt(quote['worst_price'])}",
        f"Total: {money(quote['total'])}",
        f"Mid price: {_fmt(quote['mid_price'], 4)}",
        f"Slippage vs mid: {_fmt(quote['slippage_bps'], 1)} bps",
    ]
    return "\n".join(lines) + "\n"


def quote_dict(quote: dict) -> dict:
    return {
        key: (str(value) if isinstance(value, Decimal) else value)
        for key, value in quote.items()
    }


def to_json(payload) -> str:
    return json.dumps(payload, indent=2) + "\n"
