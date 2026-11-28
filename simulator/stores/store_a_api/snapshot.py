"""Pre-renders Store A "MegaMarket" daily snapshots that the API serves.

The API container only reads these files, so all chaos decisions stay in the generator.
"""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

import pandas as pd

from simulator.stores.common import CATEGORY_LABEL, store_day
from simulator.world.chaos.public import PublicChaos, seconds_of_day
from simulator.world.chaos.scheduled import ScheduledEvents
from simulator.world.prices import World


def file_name(d: date) -> str:
    return f"megamarket_{d:%Y%m%d}.json"


def build_payload(world: World, chaos: PublicChaos, scheduled: ScheduledEvents, d: date) -> dict:
    df = store_day(world, chaos, "A", d).sort_values("store_product_id")
    items = []
    for row in df.itertuples():
        t = seconds_of_day(world.seed, "a-updated", row.store_product_id, d, lo_h=3, hi_h=7)
        camp = row.campaign_price_kurus
        items.append({
            "id": row.store_product_id,
            "barcode": row.barcode,
            "name": row.name,
            "brand": row.brand,
            "category": CATEGORY_LABEL[row.category_group],
            "price_kurus": int(row.price_kurus),
            "campaign_price_kurus": None if pd.isna(camp) else int(camp),
            "in_stock": bool(row.stock_qty > 0),
            "updated_at": f"{d}T{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}Z",
        })
    return scheduled.a_payload(d, {"date": d.isoformat(), "items": items})


def write_snapshot(out_dir: Path, world: World, chaos: PublicChaos, scheduled: ScheduledEvents, d: date) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / file_name(d)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(build_payload(world, chaos, scheduled, d), ensure_ascii=False, separators=(",", ":")))
    os.replace(tmp, path)
    return path
