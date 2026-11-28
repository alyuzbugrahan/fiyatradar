"""Store B "UcuzAl": one `;`-separated CSV per day, dropped into a local folder (stands in for SFTP).

Format: UTF-8, decimal comma, Turkish headers, own SKU codes, free-text names and no barcode.
The file's mtime is its delivery time (normally the next day at 02:00 Europe/Istanbul).
"""

from __future__ import annotations

import csv
import io
import os
from datetime import date
from pathlib import Path

import pandas as pd

from simulator.stores.common import CATEGORY_LABEL, store_day
from simulator.world.chaos.public import PublicChaos, b_delivery_time
from simulator.world.chaos.scheduled import ScheduledEvents
from simulator.world.prices import World

BASE_COLUMNS = ["urun_kodu", "urun_adi", "marka", "kategori", "fiyat", "kampanyali_fiyat", "stok_adedi"]


def file_name(d: date) -> str:
    return f"ucuzal_fiyat_{d:%Y%m%d}.csv"


def decimal_comma(kurus: int) -> str:
    """Integer kuruş to a decimal-comma TL string without float rounding: -4590 -> "-45,90"."""
    sign = "-" if kurus < 0 else ""
    return f"{sign}{abs(kurus) // 100},{abs(kurus) % 100:02d}"


def render_csv(world: World, chaos: PublicChaos, d: date) -> str:
    df = store_day(world, chaos, "B", d).sort_values("store_product_id")
    names = chaos.b_name_on(d)
    with_discount = chaos.b_has_discount_column(d)
    columns = BASE_COLUMNS + (["indirim_orani"] if with_discount else []) + ["tarih"]
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\n")
    w.writerow(columns)
    for row in df.itertuples():
        camp = row.campaign_price_kurus
        has_camp = not pd.isna(camp)
        values = [
            row.store_product_id,
            names[row.store_product_id],
            row.brand,
            CATEGORY_LABEL[row.category_group],
            decimal_comma(int(row.price_kurus)),
            decimal_comma(int(camp)) if has_camp else "",
            int(row.stock_qty),
        ]
        if with_discount:
            # The store's own discount figure is based on its correct normal price.
            values.append(f"{(1 - camp / row.true_price_kurus) * 100:.2f}".replace(".", ",") if has_camp else "")
        values.append(d.isoformat())
        w.writerow(values)
    return buf.getvalue()


def write_batch(out_dir: Path, world: World, chaos: PublicChaos, scheduled: ScheduledEvents, batch_day: date) -> list[Path]:
    """Deliver the files of `batch_day`'s batch (usually that day's snapshot; sometimes none or a late one)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    mtime = b_delivery_time(batch_day).timestamp()
    written = []
    for snap_day in chaos.b_delivers(batch_day):
        path = out_dir / file_name(snap_day)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(scheduled.b_bytes(snap_day, render_csv(world, chaos, snap_day)))
        os.replace(tmp, path)  # atomic: a reader never sees a half-written file
        os.utime(path, (mtime, mtime))
        written.append(path)
    return written
