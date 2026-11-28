"""Command-line entry point: `python -m simulator.cli <command>` (wrapped by the Makefile)."""

from __future__ import annotations

import argparse
import logging
import sys

from simulator.config.settings import REPO_ROOT, load_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="simulator")
    parser.add_argument("command", choices=["backfill", "next-day", "reset", "verify", "samples"])
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = load_settings()

    if args.command == "verify":
        from simulator.verify import run

        return 0 if run(settings) else 1

    if args.command == "samples":
        from simulator.samples import run as samples_run

        for path in samples_run(settings):
            print(f"wrote {path.relative_to(REPO_ROOT)}")
        return 0

    from simulator.engine import Simulator

    sim = Simulator(settings)
    if args.command == "backfill":
        sim.backfill()
    elif args.command == "next-day":
        sim.next_day()
    elif args.command == "reset":
        sim.reset()
    return 0


if __name__ == "__main__":
    sys.exit(main())
