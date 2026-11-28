"""Orchestrates the simulator: renders days for all stores, keeps ground truth and the clock in step."""

from __future__ import annotations

import logging
from datetime import date, timedelta

from simulator.config.settings import BACKFILL_END, BACKFILL_START, HORIZON_END, Settings
from simulator.stores.store_a_api.snapshot import write_snapshot
from simulator.stores.store_b_csv.writer import write_batch
from simulator.stores.store_c_postgres import loader
from simulator.world.catalog import build_store_map, load_products
from simulator.world.chaos.public import PublicChaos
from simulator.world.chaos.scheduled import ScheduledEvents
from simulator.world.clock import INITIAL_DATE, read_clock, write_clock
from simulator.world.prices import World
from simulator.world.truth import write_chaos_log, write_truth

log = logging.getLogger("simulator")


class Simulator:
    def __init__(self, settings: Settings):
        self.s = settings
        products = load_products()
        self.world = World(settings.seed, products)
        self.store_map = build_store_map(settings.seed, products)
        self.chaos = PublicChaos(settings.seed, self.world, self.store_map)
        self.scheduled = ScheduledEvents.load(settings.seed, settings.hidden_events_path)

    def render_day(self, conn, d: date) -> None:
        """Make day d available in all three stores (C inside one committed transaction)."""
        write_snapshot(self.s.store_a_dir, self.world, self.chaos, self.scheduled, d)
        write_batch(self.s.store_b_dir, self.world, self.chaos, self.scheduled, d)
        loader.load_day(conn, self.world, self.chaos, self.scheduled, d)
        conn.commit()

    def write_truth(self, end: date) -> None:
        write_truth(self.s, self.world, self.store_map, end)
        write_chaos_log(self.s, self.chaos.events(BACKFILL_START, end) + self.scheduled.log(BACKFILL_START, end))

    def reset(self) -> None:
        """Delete generated files, recreate store C's tables and put the clock before the first day."""
        for folder, patterns in (
            (self.s.store_a_dir, ("*.json", "*.tmp")),
            (self.s.store_b_dir, ("*.csv", "*.tmp")),
            (self.s.truth_dir, ("*.parquet",)),
        ):
            # Files only: the folders may be bind-mounted into the API container.
            for pattern in patterns:
                for f in folder.glob(pattern):
                    f.unlink()
        with loader.connect(self.s) as conn:
            loader.reset_schema(conn, self.s)
        write_clock(self.s.clock_path, INITIAL_DATE)

    def backfill(self) -> None:
        """Regenerate BACKFILL_START..BACKFILL_END from scratch. Re-running gives identical output."""
        self.reset()
        with loader.connect(self.s) as conn:
            d = BACKFILL_START
            while d <= BACKFILL_END:
                self.render_day(conn, d)
                if d.day == 1:
                    log.info("backfill: %s", d)
                d += timedelta(days=1)
        self.write_truth(BACKFILL_END)
        write_clock(self.s.clock_path, BACKFILL_END)
        log.info("backfill done: %s..%s", BACKFILL_START, BACKFILL_END)

    def next_day(self) -> date:
        """Advance the clock by one day and make that day available. Earlier days are never touched."""
        d = read_clock(self.s.clock_path) + timedelta(days=1)
        if d > HORIZON_END:
            raise RuntimeError(f"the simulation horizon ends on {HORIZON_END}")
        with loader.connect(self.s) as conn:
            self.render_day(conn, d)
        self.write_truth(d)
        write_clock(self.s.clock_path, d)  # last: a crash before this leaves the clock on the previous day
        log.info("clock advanced to %s", d)
        return d
