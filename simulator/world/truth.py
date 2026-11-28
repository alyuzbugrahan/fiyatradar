"""Writes the ground-truth parquet files to `<output_root>/simulator/_truth/`.

Ground truth is only for tests and evaluation; store outputs never include it.
"""

from __future__ import annotations

import json
from datetime import date

import pandas as pd

from simulator.config.settings import BACKFILL_START, Settings
from simulator.world.chaos.public import Event
from simulator.world.prices import World


def write_truth(settings: Settings, world: World, store_map: pd.DataFrame, end: date) -> None:
    """Write products_master, store_product_map and world_prices for BACKFILL_START..end.

    The files are rewritten in full each time: their content is a pure function of (seed, end), so this is
    idempotent and cheap (a few hundred thousand rows).
    """
    out = settings.truth_dir
    out.mkdir(parents=True, exist_ok=True)
    world.products.to_parquet(out / "products_master.parquet", index=False)
    store_map.to_parquet(out / "store_product_map.parquet", index=False)
    world.all_stores(BACKFILL_START, end).to_parquet(out / "world_prices.parquet", index=False)


def write_chaos_log(settings: Settings, events: list[Event]) -> None:
    """Write every injected problem: event_id, store, date, type, store_product_id, details (JSON)."""
    df = pd.DataFrame({
        "event_id": [e.event_id for e in events],
        "store": [e.store for e in events],
        "date": [e.date for e in events],
        "type": [e.type for e in events],
        "store_product_id": [e.store_product_id for e in events],
        "details": [json.dumps(e.details, ensure_ascii=False, sort_keys=True, default=str) for e in events],
    })
    settings.truth_dir.mkdir(parents=True, exist_ok=True)
    df.sort_values(["date", "store", "event_id"]).to_parquet(settings.truth_dir / "chaos_log.parquet", index=False)
