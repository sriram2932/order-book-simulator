"""Run the sample scenario and a short seeded simulation."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from order_book_simulator.cli import main

if __name__ == "__main__":
    print("Sample scenario")
    print("===============")
    main(["replay"])
    print()
    print("Seeded simulation, 500 steps")
    print("============================")
    main(["simulate", "--steps", "500", "--seed", "7"])
