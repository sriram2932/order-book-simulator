import unittest
from decimal import Decimal

from order_book_simulator.book import OrderBook
from order_book_simulator.model import Order, OrderStatus, OrderType, Side, TimeInForce


def limit(order_id, side, price, quantity, tif=TimeInForce.GTC):
    return Order(order_id, side, OrderType.LIMIT, quantity,
                 price=Decimal(price), time_in_force=tif)


def market(order_id, side, quantity):
    return Order(order_id, side, OrderType.MARKET, quantity)


class MatchingTests(unittest.TestCase):
    def setUp(self):
        self.book = OrderBook()

    def test_resting_limit_orders_set_best_bid_and_ask(self):
        self.book.submit(limit("B1", Side.BUY, "9.99", 500))
        self.book.submit(limit("A1", Side.SELL, "10.01", 300))
        self.assertEqual(self.book.best_bid(), Decimal("9.99"))
        self.assertEqual(self.book.best_ask(), Decimal("10.01"))
        self.assertEqual(self.book.spread(), Decimal("0.02"))
        self.assertEqual(self.book.mid_price(), Decimal("10.00"))

    def test_trade_prints_at_resting_price_not_incoming(self):
        self.book.submit(limit("A1", Side.SELL, "10.01", 600))
        result = self.book.submit(limit("B1", Side.BUY, "10.05", 600))
        self.assertEqual(result.trades[0].price, Decimal("10.01"))
        self.assertEqual(result.order.status, OrderStatus.FILLED)

    def test_best_price_fills_before_worse_price(self):
        self.book.submit(limit("A1", Side.SELL, "10.03", 500))
        self.book.submit(limit("A2", Side.SELL, "10.01", 500))
        result = self.book.submit(market("B1", Side.BUY, 500))
        self.assertEqual(result.trades[0].sell_order_id, "A2")

    def test_time_priority_at_same_price(self):
        self.book.submit(limit("B1", Side.BUY, "9.99", 500))
        self.book.submit(limit("B2", Side.BUY, "9.99", 500))
        result = self.book.submit(market("A1", Side.SELL, 600))
        self.assertEqual([t.buy_order_id for t in result.trades], ["B1", "B2"])
        self.assertEqual([t.quantity for t in result.trades], [500, 100])
        resting = self.book.get_order("B2")
        self.assertEqual(resting.remaining, 400)
        self.assertEqual(resting.status, OrderStatus.PARTIALLY_FILLED)

    def test_partial_fill_of_incoming_rests_the_remainder(self):
        self.book.submit(limit("A1", Side.SELL, "10.01", 200))
        result = self.book.submit(limit("B1", Side.BUY, "10.01", 500))
        self.assertTrue(result.resting)
        self.assertEqual(result.order.remaining, 300)
        self.assertEqual(self.book.best_bid(), Decimal("10.01"))
        self.assertIsNone(self.book.best_ask())

    def test_non_crossing_limit_does_not_trade(self):
        self.book.submit(limit("A1", Side.SELL, "10.02", 200))
        result = self.book.submit(limit("B1", Side.BUY, "10.01", 200))
        self.assertEqual(result.trades, [])
        self.assertEqual(self.book.spread(), Decimal("0.01"))

    def test_market_order_walks_levels_and_cancels_remainder(self):
        self.book.submit(limit("A1", Side.SELL, "10.01", 200))
        self.book.submit(limit("A2", Side.SELL, "10.03", 200))
        result = self.book.submit(market("B1", Side.BUY, 500))
        self.assertEqual(result.filled_quantity, 400)
        self.assertEqual(result.order.status, OrderStatus.CANCELLED)
        self.assertEqual(result.average_price, Decimal("10.02"))

    def test_market_order_on_empty_book_fills_nothing(self):
        result = self.book.submit(market("B1", Side.BUY, 100))
        self.assertEqual(result.filled_quantity, 0)
        self.assertIsNone(result.average_price)
        self.assertEqual(result.order.status, OrderStatus.CANCELLED)

    def test_ioc_fills_what_it_can_and_cancels_rest(self):
        self.book.submit(limit("A1", Side.SELL, "10.01", 300))
        result = self.book.submit(
            limit("B1", Side.BUY, "10.02", 500, tif=TimeInForce.IOC))
        self.assertEqual(result.filled_quantity, 300)
        self.assertFalse(result.resting)
        self.assertEqual(result.order.status, OrderStatus.CANCELLED)
        self.assertIsNone(self.book.best_bid())

    def test_fok_fills_in_full_when_liquidity_is_there(self):
        self.book.submit(limit("A1", Side.SELL, "10.01", 300))
        self.book.submit(limit("A2", Side.SELL, "10.02", 300))
        result = self.book.submit(
            limit("B1", Side.BUY, "10.02", 500, tif=TimeInForce.FOK))
        self.assertEqual(result.filled_quantity, 500)
        self.assertEqual(result.order.status, OrderStatus.FILLED)

    def test_fok_trades_nothing_when_short(self):
        self.book.submit(limit("A1", Side.SELL, "10.01", 300))
        result = self.book.submit(
            limit("B1", Side.BUY, "10.01", 500, tif=TimeInForce.FOK))
        self.assertEqual(result.trades, [])
        self.assertEqual(result.order.status, OrderStatus.CANCELLED)
        # The resting order is untouched.
        self.assertEqual(self.book.get_order("A1").remaining, 300)

    def test_fok_respects_limit_price(self):
        self.book.submit(limit("A1", Side.SELL, "10.05", 1000))
        result = self.book.submit(
            limit("B1", Side.BUY, "10.02", 500, tif=TimeInForce.FOK))
        self.assertEqual(result.filled_quantity, 0)

    def test_sell_limit_crossing_down_gets_resting_bid_price(self):
        self.book.submit(limit("B1", Side.BUY, "10.00", 400))
        result = self.book.submit(limit("A1", Side.SELL, "9.99", 400))
        self.assertEqual(result.trades[0].price, Decimal("10.00"))


class CancelAmendTests(unittest.TestCase):
    def setUp(self):
        self.book = OrderBook()
        self.book.submit(limit("B1", Side.BUY, "9.99", 500))
        self.book.submit(limit("B2", Side.BUY, "9.99", 500))

    def test_cancel_removes_order(self):
        self.book.cancel("B1")
        result = self.book.submit(market("A1", Side.SELL, 100))
        self.assertEqual(result.trades[0].buy_order_id, "B2")

    def test_cancel_unknown_order_raises(self):
        with self.assertRaises(ValueError):
            self.book.cancel("NOPE")

    def test_cancel_filled_order_raises(self):
        self.book.submit(market("A1", Side.SELL, 1000))
        with self.assertRaises(ValueError):
            self.book.cancel("B1")

    def test_quantity_cut_keeps_queue_place(self):
        self.book.amend("B1", new_quantity=300)
        result = self.book.submit(market("A1", Side.SELL, 400))
        self.assertEqual([t.buy_order_id for t in result.trades], ["B1", "B2"])
        self.assertEqual([t.quantity for t in result.trades], [300, 100])

    def test_price_amend_loses_queue_place(self):
        self.book.amend("B1", new_price="9.99", new_quantity=600)
        result = self.book.submit(market("A1", Side.SELL, 100))
        self.assertEqual(result.trades[0].buy_order_id, "B2")

    def test_amend_to_crossing_price_trades(self):
        self.book.submit(limit("A1", Side.SELL, "10.01", 200))
        result = self.book.amend("B1", new_price="10.01")
        self.assertEqual(result.filled_quantity, 200)
        self.assertEqual(result.trades[0].price, Decimal("10.01"))

    def test_amend_quantity_must_exceed_filled(self):
        self.book.submit(market("A1", Side.SELL, 300))
        with self.assertRaises(ValueError):
            self.book.amend("B1", new_quantity=300)

    def test_amend_unknown_order_raises(self):
        with self.assertRaises(ValueError):
            self.book.amend("NOPE", new_price="9.98")


class ValidationTests(unittest.TestCase):
    def test_duplicate_order_id_rejected(self):
        book = OrderBook()
        book.submit(limit("B1", Side.BUY, "9.99", 100))
        with self.assertRaises(ValueError):
            book.submit(limit("B1", Side.BUY, "9.98", 100))

    def test_off_tick_price_rejected(self):
        book = OrderBook(tick_size="0.01")
        with self.assertRaises(ValueError):
            book.submit(limit("B1", Side.BUY, "9.995", 100))

    def test_zero_quantity_rejected(self):
        with self.assertRaises(ValueError):
            limit("B1", Side.BUY, "9.99", 0)

    def test_limit_order_needs_price(self):
        with self.assertRaises(ValueError):
            Order("B1", Side.BUY, OrderType.LIMIT, 100)

    def test_market_order_must_not_carry_price(self):
        with self.assertRaises(ValueError):
            Order("B1", Side.BUY, OrderType.MARKET, 100, price=Decimal("9.99"))


class DepthAndQuoteTests(unittest.TestCase):
    def setUp(self):
        self.book = OrderBook()
        self.book.submit(limit("B1", Side.BUY, "9.99", 500))
        self.book.submit(limit("B2", Side.BUY, "9.98", 1000))
        self.book.submit(limit("A1", Side.SELL, "10.01", 300))
        self.book.submit(limit("A2", Side.SELL, "10.01", 200))
        self.book.submit(limit("A3", Side.SELL, "10.03", 1000))

    def test_depth_aggregates_by_price_best_first(self):
        asks = self.book.depth(Side.SELL)
        self.assertEqual([r["price"] for r in asks],
                         [Decimal("10.01"), Decimal("10.03")])
        self.assertEqual(asks[0]["quantity"], 500)
        self.assertEqual(asks[0]["orders"], 2)
        self.assertEqual(asks[1]["cumulative"], 1500)
        bids = self.book.depth(Side.BUY)
        self.assertEqual(bids[0]["price"], Decimal("9.99"))

    def test_imbalance(self):
        # Bids 1500, asks 1500 in top levels.
        self.assertEqual(self.book.imbalance(), Decimal("0.5"))

    def test_quote_buy_walks_book_without_trading(self):
        quote = self.book.quote(Side.BUY, 1000)
        self.assertEqual(quote["fillable"], 1000)
        self.assertEqual(quote["levels_used"], 2)
        self.assertEqual(quote["worst_price"], Decimal("10.03"))
        # 500 at 10.01 and 500 at 10.03.
        self.assertEqual(quote["average_price"], Decimal("10.02"))
        self.assertGreater(quote["slippage_bps"], 0)
        self.assertEqual(self.book.trades, [])
        self.assertEqual(self.book.best_ask(), Decimal("10.01"))

    def test_quote_bigger_than_book_reports_unfilled(self):
        quote = self.book.quote(Side.BUY, 5000)
        self.assertEqual(quote["fillable"], 1500)
        self.assertEqual(quote["unfilled"], 3500)

    def test_quote_sell_slippage_is_positive_when_giving_up(self):
        quote = self.book.quote(Side.SELL, 1500)
        self.assertLess(quote["average_price"], Decimal("10.00"))
        self.assertGreater(quote["slippage_bps"], 0)

    def test_vwap_and_volume(self):
        self.book.submit(market("B9", Side.BUY, 500))
        self.book.submit(market("B10", Side.BUY, 500))
        self.assertEqual(self.book.total_volume(), 1000)
        self.assertEqual(self.book.vwap(), Decimal("10.02"))

    def test_empty_book_views_are_none(self):
        empty = OrderBook()
        self.assertIsNone(empty.best_bid())
        self.assertIsNone(empty.spread())
        self.assertIsNone(empty.mid_price())
        self.assertIsNone(empty.vwap())
        self.assertIsNone(empty.imbalance())


if __name__ == "__main__":
    unittest.main()
