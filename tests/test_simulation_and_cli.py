import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from pathlib import Path

from order_book_simulator.cli import main
from order_book_simulator.simulation import replay, simulate

DATA = Path(__file__).resolve().parent.parent / "data" / "sample_events.json"


def sample_events():
    return json.loads(DATA.read_text(encoding="utf-8"))["events"]


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.outcome = replay(sample_events())
        self.book = self.outcome["book"]

    def test_sample_scenario_trade_count_and_volume(self):
        # B4 takes 600 + 100, A4 takes 500 + 100, B6 takes 700, A5 takes 300.
        self.assertEqual(len(self.book.trades), 6)
        self.assertEqual(self.book.total_volume(), 2300)

    def test_sample_scenario_final_book(self):
        self.assertEqual(self.book.best_bid(), Decimal("10.00"))
        self.assertEqual(self.book.best_ask(), Decimal("10.03"))
        self.assertEqual(self.book.spread(), Decimal("0.03"))
        self.assertEqual(self.book.last_trade_price, Decimal("10.00"))
        remaining = {o.order_id: o.remaining for o in self.book.open_orders()}
        self.assertEqual(remaining, {"B3": 100, "A2": 1200})

    def test_price_improvement_in_sample(self):
        # B4 was willing to pay 10.05 and paid 10.01 then 10.02.
        first = self.book.trades[0]
        self.assertEqual(first.price, Decimal("10.01"))
        self.assertEqual(first.quantity, 600)
        self.assertEqual(self.book.trades[1].price, Decimal("10.02"))

    def test_fok_event_traded_nothing(self):
        entry = self.outcome["log"][8]
        self.assertEqual(entry["order_id"], "B5")
        self.assertEqual(entry["filled"], 0)
        self.assertIn("fill or kill", entry["reason"])

    def test_ioc_event_cancelled_remainder(self):
        entry = self.outcome["log"][9]
        self.assertEqual(entry["order_id"], "B6")
        self.assertEqual(entry["filled"], 700)
        self.assertEqual(entry["status"], "cancelled")

    def test_unknown_action_raises(self):
        with self.assertRaises(ValueError):
            replay([{"action": "explode", "order_id": "X"}])

    def test_bad_order_in_replay_raises(self):
        with self.assertRaises(ValueError):
            replay([{"order_id": "X", "side": "hold", "quantity": 10}])


class SimulateTests(unittest.TestCase):
    def test_simulation_is_deterministic_for_a_seed(self):
        first = simulate(steps=300, seed=7)
        second = simulate(steps=300, seed=7)
        self.assertEqual(first["trades"], second["trades"])
        self.assertEqual(first["volume"], second["volume"])
        self.assertEqual(first["vwap"], second["vwap"])

    def test_different_seed_gives_different_flow(self):
        first = simulate(steps=300, seed=7)
        other = simulate(steps=300, seed=8)
        self.assertNotEqual(
            (first["trades"], first["volume"]), (other["trades"], other["volume"]))

    def test_simulation_trades_and_keeps_a_book(self):
        outcome = simulate(steps=500, seed=7)
        self.assertGreater(outcome["trades"], 0)
        self.assertGreater(outcome["volume"], 0)
        self.assertIsNotNone(outcome["average_spread"])
        book = outcome["book"]
        if book.best_bid() is not None and book.best_ask() is not None:
            self.assertLess(book.best_bid(), book.best_ask())

    def test_book_never_crossed_during_simulation(self):
        # Checked at the end for several seeds. A crossed book would mean
        # matching missed a trade.
        for seed in range(5):
            book = simulate(steps=400, seed=seed)["book"]
            if book.best_bid() is not None and book.best_ask() is not None:
                self.assertLess(book.best_bid(), book.best_ask(), f"seed {seed}")

    def test_zero_steps_rejected(self):
        with self.assertRaises(ValueError):
            simulate(steps=0)


class CliTests(unittest.TestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_replay_text(self):
        code, out, _ = self.run_cli(["replay"])
        self.assertEqual(code, 0)
        self.assertIn("Best bid 10.00", out)
        self.assertIn("fill or kill", out)

    def test_replay_json(self):
        code, out, _ = self.run_cli(["replay", "--format", "json"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["book"]["best_bid"], "10.00")
        self.assertEqual(len(payload["trades"]), 6)

    def test_replay_csv(self):
        code, out, _ = self.run_cli(["replay", "--format", "csv"])
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("trade_id,price,quantity"))

    def test_replay_markdown(self):
        code, out, _ = self.run_cli(["replay", "--format", "markdown"])
        self.assertEqual(code, 0)
        self.assertIn("## Asks", out)

    def test_simulate_text(self):
        code, out, _ = self.run_cli(["simulate", "--steps", "200", "--seed", "3"])
        self.assertEqual(code, 0)
        self.assertIn("Simulated 200 steps", out)

    def test_quote_command(self):
        code, out, _ = self.run_cli(
            ["quote", "--side", "buy", "--quantity", "1000"])
        self.assertEqual(code, 0)
        self.assertIn("Fillable now: 1,000", out)

    def test_missing_file_is_exit_2(self):
        code, _, err = self.run_cli(["replay", "--file", "/nonexistent.json"])
        self.assertEqual(code, 2)
        self.assertIn("Error", err)


if __name__ == "__main__":
    unittest.main()
