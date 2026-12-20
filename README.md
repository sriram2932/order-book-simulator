# Order Book Simulator

I wanted to understand what actually happens between pressing buy and getting filled, so I built the matching engine myself. This is a price time priority limit order book in pure Python. Standard library only, no broker connection, no live market data.

## What it does

- Limit and market orders, matched best price first, then first come first served at the same price.
- Trades print at the resting order's price. If you bid 10.05 and the best ask is 10.01, you pay 10.01, not 10.05. That price improvement is the bit most people never see.
- Time in force: GTC rests in the book, IOC fills what it can now and cancels the rest, FOK fills in full now or not at all.
- Cancel, and amend. Cutting the quantity keeps your queue place. Changing the price or raising the quantity sends you to the back of the queue, which is how most venues treat it.
- A depth snapshot with best bid, best ask, spread in basis points, mid price, and how lopsided the top five levels are.
- A quote command that walks the book without trading, so you can see the average price and slippage of a big order before placing it.
- Replay a list of events from a JSON file, or run a seeded simulated order flow and watch the spread and depth move.

## Run it

```bash
python3 scripts/demo.py
python3 -m order_book_simulator replay
python3 -m order_book_simulator simulate --steps 500 --seed 7
python3 -m order_book_simulator quote --side buy --quantity 1000
python3 -m order_book_simulator replay --format json
python3 -m order_book_simulator replay --format csv
python3 -m order_book_simulator replay --format markdown
```

Exit code 0 means fine, 2 means bad input.

## The sample scenario

`data/sample_events.json` has 13 made up events for one simulated share. Bids stack up at 9.98 and 9.99, asks at 10.01 to 10.03. Then the interesting parts happen:

- B4 bids 10.05 for 700 and pays 10.01 for the first 600 and 10.02 for the last 100. Average 10.0114, well under the 10.05 limit.
- A4 sells 600 at market. B2, who queued first at 9.99, fills in full. B3, behind B2 at the same price, only gets 100 of 500. That is time priority doing its job.
- B5 wants 5,000 fill or kill at 10.03 or better. Only 1,900 is available, so nothing trades at all and the resting orders are untouched.
- B6 is immediate or cancel for 1,000 at 10.02. It takes the 700 left at 10.02 and the other 300 is cancelled instead of resting.
- B3 amends up to 10.00, then A5 sells 300 with a 9.99 limit and still gets 10.00, the resting price.

Final book: best bid 10.00 (100 left), best ask 10.03 (1,200), spread 0.03 or 30.0 bps, mid 10.015. Six trades, volume 2,300, VWAP 10.0070. The bid side is only 7.7% of the top five levels, so the book is heavily offer side at the end.

Buying 1,000 against that final book costs an average 10.03, which is 15.0 bps of slippage against the mid. The quote command shows that without placing the order.

## The simulation

`simulate` generates order flow around a fair price that wanders a tick at a time. Most orders are limit orders near the fair price, about 18% are market orders, about 12% of steps cancel a resting order. The seed is fixed, so every run with the same seed gives the same result.

With 500 steps and seed 7: 324 limit orders, 97 market orders, 79 cancels, 204 trades, volume 46,500, VWAP 9.9133, average spread 0.0357. The book ends at 9.83 bid, 9.90 ask.

That flow is a toy. Real order flow has informed traders, market makers reacting to each other, fees, latency and queues far longer than this. The point here is to exercise the matching rules, not to model a market.

## Use it as a library

```python
from decimal import Decimal
from order_book_simulator import Order, OrderBook, OrderType, Side

book = OrderBook(symbol="SIM", tick_size="0.01")
book.submit(Order("A1", Side.SELL, OrderType.LIMIT, 600, price=Decimal("10.01")))
result = book.submit(Order("B1", Side.BUY, OrderType.LIMIT, 600, price=Decimal("10.05")))
print(result.trades[0].price)  # 10.01, the resting price
print(book.spread(), book.mid_price(), book.vwap())
```

Prices are `Decimal` and must be a multiple of the tick size. Quantities are whole shares.

## Tests

```bash
python3 -m unittest discover -s tests
```

52 tests, all passing. They cover price and time priority, price improvement, partial fills, IOC and FOK, market orders walking levels, cancel and amend queue rules, tick validation, depth aggregation, quote slippage, the sample scenario end to end, and that the book is never left crossed after a simulation.

## Honest scope

This is a learning model with simplified assumptions. Sample and simulated data only. No live market data, no broker connection, no order routing, no fees, no auctions, no stop orders, no self trade prevention, and one symbol per book. Nothing here is financial advice, and nothing here places a real order.

## Licence

MIT. See LICENSE.
