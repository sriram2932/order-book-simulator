"""Command line interface.

Exit codes: 0 fine, 2 bad input. There is no exit code 1 case here,
nothing in this tool passes or fails a threshold.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .model import parse_side
from .report import (
    book_markdown,
    book_text,
    quote_dict,
    quote_text,
    to_json,
    trades_csv,
    trades_text,
)
from .simulation import replay, simulate

DEFAULT_DATA = Path(__file__).resolve().parent.parent / "data" / "sample_events.json"


def _load_events(path: str) -> tuple[list[dict], str, str]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return raw, "SIM", "0.01"
    if isinstance(raw, dict) and isinstance(raw.get("events"), list):
        return raw["events"], str(raw.get("symbol", "SIM")), str(raw.get("tick_size", "0.01"))
    raise ValueError("event file must be a list, or an object with an events list")


def _emit(text: str, output: str | None) -> None:
    if output:
        Path(output).write_text(text, encoding="utf-8")
        print(f"Wrote {output}")
    else:
        sys.stdout.write(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="order-book-simulator",
        description="Price time priority limit order book, simulated only.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    replay_parser = sub.add_parser("replay", help="replay submit/cancel/amend events from JSON")
    replay_parser.add_argument("--file", default=str(DEFAULT_DATA))
    replay_parser.add_argument("--levels", type=int, default=10)
    replay_parser.add_argument("--format", choices=["text", "markdown", "json", "csv"], default="text")
    replay_parser.add_argument("--output")

    sim_parser = sub.add_parser("simulate", help="run a seeded simulated order flow")
    sim_parser.add_argument("--steps", type=int, default=500)
    sim_parser.add_argument("--seed", type=int, default=7)
    sim_parser.add_argument("--start-price", default="10.00")
    sim_parser.add_argument("--levels", type=int, default=10)
    sim_parser.add_argument("--format", choices=["text", "markdown", "json", "csv"], default="text")
    sim_parser.add_argument("--output")

    quote_parser = sub.add_parser("quote", help="what would an order pay, without trading")
    quote_parser.add_argument("--file", default=str(DEFAULT_DATA))
    quote_parser.add_argument("--side", required=True, choices=["buy", "sell"])
    quote_parser.add_argument("--quantity", type=int, required=True)
    quote_parser.add_argument("--format", choices=["text", "json"], default="text")
    quote_parser.add_argument("--output")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "replay":
            events, symbol, tick = _load_events(args.file)
            outcome = replay(events, symbol=symbol, tick_size=tick)
            book = outcome["book"]
            if args.format == "json":
                _emit(to_json({"log": outcome["log"], "book": book.snapshot(args.levels),
                               "trades": [t.to_dict() for t in book.trades]}), args.output)
            elif args.format == "csv":
                _emit(trades_csv(book), args.output)
            elif args.format == "markdown":
                _emit(book_markdown(book, args.levels), args.output)
            else:
                log_lines = []
                for entry in outcome["log"]:
                    line = (f"Event {entry['event']:>2} {entry['action']:<6} "
                            f"{entry['order_id']:<4} {entry['status']}")
                    if entry.get("filled"):
                        line += f", filled {entry['filled']:,}"
                    if entry.get("average_price"):
                        line += f" at avg {float(entry['average_price']):,.4f}"
                    if entry.get("reason"):
                        line += f" ({entry['reason']})"
                    log_lines.append(line)
                _emit("\n".join(log_lines) + "\n\n" + trades_text(book) + "\n"
                      + book_text(book, args.levels), args.output)
        elif args.command == "simulate":
            outcome = simulate(steps=args.steps, seed=args.seed, start_price=args.start_price)
            book = outcome["book"]
            summary = {
                "steps": outcome["steps"],
                "seed": outcome["seed"],
                "submitted": outcome["submitted"],
                "trades": outcome["trades"],
                "volume": outcome["volume"],
                "vwap": str(outcome["vwap"]) if outcome["vwap"] is not None else None,
                "average_spread": (
                    str(outcome["average_spread"])
                    if outcome["average_spread"] is not None else None
                ),
                "average_mid": (
                    str(outcome["average_mid"])
                    if outcome["average_mid"] is not None else None
                ),
                "final_fair_price": str(outcome["final_fair_price"]),
            }
            if args.format == "json":
                _emit(to_json({"summary": summary, "book": book.snapshot(args.levels)}), args.output)
            elif args.format == "csv":
                _emit(trades_csv(book), args.output)
            elif args.format == "markdown":
                _emit(book_markdown(book, args.levels), args.output)
            else:
                header = (
                    f"Simulated {outcome['steps']} steps, seed {outcome['seed']}: "
                    f"{outcome['submitted']['limit']} limit, "
                    f"{outcome['submitted']['market']} market, "
                    f"{outcome['submitted']['cancel']} cancels.\n"
                    f"Trades {outcome['trades']}, volume {outcome['volume']:,}, "
                    f"VWAP {outcome['vwap']:.4f}, "
                    f"average spread {outcome['average_spread']:.4f}.\n\n"
                )
                _emit(header + book_text(book, args.levels), args.output)
        elif args.command == "quote":
            events, symbol, tick = _load_events(args.file)
            book = replay(events, symbol=symbol, tick_size=tick)["book"]
            quote = book.quote(parse_side(args.side), args.quantity)
            if args.format == "json":
                _emit(to_json(quote_dict(quote)), args.output)
            else:
                _emit(quote_text(quote), args.output)
    except (ValueError, FileNotFoundError, json.JSONDecodeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
