"""Writes the ground-truth parquet files to `<output_root>/simulator/_truth/`.

Ground truth is only for tests and evaluation; store outputs never include it.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from simulator.config.settings import BACKFILL_START, Settings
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
