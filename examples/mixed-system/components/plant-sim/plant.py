"""Host simulator of a tank: inflow when the valve is open, constant outflow."""
import argparse
import sys

INFLOW, OUTFLOW, CAPACITY = 12, 5, 1000


def step(level: int, valve_open: bool) -> int:
    return max(0, min(CAPACITY, level + (INFLOW if valve_open else 0) - OUTFLOW))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cycles", type=int, default=500)
    args = parser.parse_args()
    level, valve = 500, False
    low, high = CAPACITY, 0
    for _ in range(args.cycles):
        valve = True if level < 300 else False if level > 700 else valve
        level = step(level, valve)
        low, high = min(low, level), max(high, level)
    print(f"{args.cycles} cycles: level stayed between {low} and {high}")
    return 0 if 250 <= low and high <= 750 else 1


if __name__ == "__main__":
    sys.exit(main())
