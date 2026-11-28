"""Store C "Kasa": loads the simulated OLTP state into Postgres day by day.

`products` holds current state (barcode changes overwrite in place); `prices` is an append-only change log.
Rows are inserted in a deterministic order, so SERIAL/BIGSERIAL ids are identical across runs.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import psycopg
from psycopg import sql

from simulator.config.settings import BACKFILL_START, Settings
from simulator.stores.common import CATEGORY_LABEL, store_day
from simulator.world.chaos.public import PublicChaos, seconds_of_day
from simulator.world.chaos.scheduled import ScheduledEvents
from simulator.world.prices import World
from simulator.world.rng import hash_to_int
from simulator.world.text import turkish_upper

SCHEMA_SQL = Path(__file__).with_name("schema.sql")
PRODUCTS_CREATED_FROM = datetime(2025, 1, 1)


def connect(settings: Settings, db: str | None = None, readonly: bool = False, autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(settings.pg_dsn(readonly=readonly, db=db), autocommit=autocommit)


def reset_schema(conn: psycopg.Connection, settings: Settings) -> None:
    """Drop and recreate the store tables, then (re)grant the read-only role."""
    conn.execute(SCHEMA_SQL.read_text())
    ensure_readonly_role(conn, settings)
    conn.commit()


def ensure_readonly_role(conn: psycopg.Connection, settings: Settings) -> None:
    """Create or update the SELECT-only login role. Idempotent."""
    user = sql.Identifier(settings.store_c_readonly_user)
    pwd = sql.Literal(settings.store_c_readonly_password)
    exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (settings.store_c_readonly_user,)).fetchone()
    conn.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}" if exists else "CREATE ROLE {} LOGIN PASSWORD {}").format(user, pwd))
    db = conn.execute("SELECT current_database()").fetchone()[0]
    conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(db), user))
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(user))
    conn.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA public TO {}").format(user))


def numeric(kurus: int) -> str:
    sign = "-" if kurus < 0 else ""
    return f"{sign}{abs(kurus) // 100}.{abs(kurus) % 100:02d}"


def state(world: World, chaos: PublicChaos, d: date) -> pd.DataFrame:
    """C's price/campaign/stock status per product_id on day d (index = product_id)."""
    df = store_day(world, chaos, "C", d)
    return pd.DataFrame({
        "price": df["price_kurus"].to_numpy(),
        "campaign_price": df["campaign_price_kurus"].to_numpy(),
        "stock_status": (df["stock_qty"] > 0).map({True: "VAR", False: "YOK"}).to_numpy(),
    }, index=df["store_product_id"].astype(int).to_numpy())


def change_rows(world: World, chaos: PublicChaos, d: date) -> pd.DataFrame:
    """Price rows written on day d: every product on the first day, afterwards only changed products."""
    today = state(world, chaos, d)
    if d > BACKFILL_START:
        prev = state(world, chaos, d - timedelta(days=1))
        same = (
            (today["price"] == prev["price"])
            & (today["campaign_price"].fillna(-1) == prev["campaign_price"].fillna(-1))
            & (today["stock_status"] == prev["stock_status"])
        )
        today = today[~same.to_numpy()]
    rows = today.rename_axis("product_id").reset_index()
    rows["updated_at"] = [
        datetime.combine(d, datetime.min.time()) + timedelta(seconds=seconds_of_day(world.seed, "c-updated", pid, d, lo_h=6, hi_h=23))
        for pid in rows["product_id"]
    ]
    rows = rows.sort_values(["updated_at", "product_id"]).reset_index(drop=True)
    rows.attrs["n_products"] = len(chaos.skus("C"))
    return rows


def product_rows(world: World, chaos: PublicChaos) -> list[tuple]:
    m = chaos.store_map[chaos.store_map["store"] == "C"].merge(world.products, on="master_id")
    barcodes = chaos.c_initial_barcodes()
    out = []
    for row in m.itertuples():
        pid = int(row.store_product_id)
        created = PRODUCTS_CREATED_FROM + timedelta(seconds=hash_to_int(world.seed, "c-created", pid) % (365 * 86400))
        out.append((pid, barcodes[pid], turkish_upper(row.name), row.brand,
                    turkish_upper(CATEGORY_LABEL[row.category_group]), created))
    return out


def load_day(conn: psycopg.Connection, world: World, chaos: PublicChaos, scheduled: ScheduledEvents, d: date) -> int:
    """Apply day d to the database inside the caller's transaction. Returns the number of price rows written.

    Skips the price rows if day d is already loaded, so an interrupted `next-day` can be re-run safely.
    """
    if d == BACKFILL_START and not conn.execute("SELECT 1 FROM products LIMIT 1").fetchone():
        with conn.cursor().copy("COPY products (product_id, barcode, name, brand, category, created_at) FROM STDIN") as cp:
            for r in product_rows(world, chaos):
                cp.write_row(r)
        conn.execute("SELECT setval('products_product_id_seq', (SELECT max(product_id) FROM products))")
    for pid, _old, new in chaos.c_barcode_overwrites(d):
        conn.execute("UPDATE products SET barcode = %s WHERE product_id = %s", (new, pid))
    if conn.execute("SELECT 1 FROM prices WHERE updated_at >= %s LIMIT 1", (d,)).fetchone():
        return 0
    rows = scheduled.c_rows(d, change_rows(world, chaos, d))
    with conn.cursor().copy("COPY prices (product_id, price, campaign_price, stock_status, updated_at) FROM STDIN") as cp:
        for r in rows.itertuples():
            camp = r.campaign_price
            cp.write_row((r.product_id, numeric(int(r.price)), None if pd.isna(camp) else numeric(int(camp)),
                          r.stock_status, r.updated_at))
    return len(rows)
