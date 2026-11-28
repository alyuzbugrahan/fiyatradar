"""Store C (Postgres), backfill idempotency, `next-day` and scheduled events. Needs `make up`."""

import hashlib
import json
from datetime import date, timedelta

import pandas as pd
import psycopg
import pytest
import yaml
from psycopg import sql

from simulator.config.settings import BACKFILL_END, BACKFILL_START, load_settings
from simulator.engine import Simulator
from simulator.scripts.fetch_products import is_valid_ean13
from simulator.stores.store_c_postgres import loader
from simulator.world.chaos.public import BARCODE_OVERWRITE_DAY
from simulator.world.clock import read_clock

pytestmark = pytest.mark.db
TEST_DB_SUFFIX = "_test"


@pytest.fixture(scope="module")
def sim(tmp_path_factory):
    base = load_settings()
    try:
        admin = loader.connect(base, autocommit=True)
    except psycopg.OperationalError:
        pytest.skip("store C Postgres is not reachable (run `make up`)")
    db = base.store_c_db + TEST_DB_SUFFIX
    admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(db)))
    admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db)))
    sim = Simulator(base.with_(output_root=tmp_path_factory.mktemp("c"), store_c_db=db))
    sim.backfill()
    yield sim
    admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(db)))
    admin.close()


def q(sim, query, *args, readonly=False):
    with loader.connect(sim.s, readonly=readonly) as conn:
        return conn.execute(query, args).fetchall()


def snapshot_hash(sim, before: date) -> str:
    """Hash of everything a store published for days before `before`."""
    h = hashlib.sha256()
    for f in sorted(sim.s.store_b_dir.glob("*.csv")):
        if f.name < f"ucuzal_fiyat_{before:%Y%m%d}.csv":
            h.update(f.name.encode() + f.read_bytes() + str(int(f.stat().st_mtime)).encode())
    for f in sorted(sim.s.store_a_dir.glob("*.json")):
        if f.name < f"megamarket_{before:%Y%m%d}.json":
            h.update(f.read_bytes())
    for row in q(sim, "SELECT * FROM prices WHERE updated_at < %s ORDER BY id", before):
        h.update(repr(row).encode())
    wp = pd.read_parquet(sim.s.truth_dir / "world_prices.parquet")
    h.update(wp[wp["date"] < before].to_csv(index=False).encode())
    return h.hexdigest()


def test_readonly_user_can_select_but_not_write(sim):
    assert q(sim, "SELECT count(*) FROM products", readonly=True)[0][0] > 0
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(sim, "INSERT INTO products (name, created_at) VALUES ('x', now())", readonly=True)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(sim, "UPDATE prices SET price = 0", readonly=True)


def test_products_table(sim):
    total, with_barcode = q(sim, "SELECT count(*), count(barcode) FROM products")[0]
    assert 0.02 <= 1 - with_barcode / total <= 0.08
    names = [r[0] for r in q(sim, "SELECT name FROM products")]
    assert all(n == n.upper() and "i" not in n for n in names)  # Turkish upper: i -> İ
    types = dict(q(sim, "SELECT column_name, data_type FROM information_schema.columns WHERE table_name='prices'"))
    assert types["updated_at"] == "timestamp without time zone"


def test_prices_is_a_change_log(sim):
    rows = q(sim, "SELECT product_id, price, campaign_price, stock_status, updated_at FROM prices ORDER BY product_id, updated_at, id")
    df = pd.DataFrame(rows, columns=["pid", "price", "camp", "status", "ts"])
    days = (BACKFILL_END - BACKFILL_START).days + 1
    assert len(df) < df["pid"].nunique() * days * 0.25  # far fewer rows than a daily snapshot
    prev = df.groupby("pid").shift()
    same = (df["price"] == prev["price"]) & (df["camp"].fillna(-1) == prev["camp"].fillna(-1)) & (df["status"] == prev["status"])
    assert not same.any()
    assert df["ts"].dt.hour.between(6, 22).all()


def test_barcode_overwrite_is_in_place(sim):
    changes = sim.chaos.c_barcode_overwrites(BARCODE_OVERWRITE_DAY)
    assert len(changes) == 5
    for pid, old, new in changes:
        assert q(sim, "SELECT barcode FROM products WHERE product_id = %s", pid)[0][0] == new
        assert is_valid_ean13(new) and not q(sim, "SELECT 1 FROM products WHERE barcode = %s", old)


def test_backfill_is_idempotent(sim):
    before = snapshot_hash(sim, BACKFILL_END + timedelta(days=1))
    sim.backfill()
    assert snapshot_hash(sim, BACKFILL_END + timedelta(days=1)) == before
    assert read_clock(sim.s.clock_path) == BACKFILL_END


def test_next_day_adds_a_day_and_keeps_history(sim):
    first_new = BACKFILL_END + timedelta(days=1)
    before = snapshot_hash(sim, first_new)
    assert sim.next_day() == first_new
    assert read_clock(sim.s.clock_path) == first_new
    assert snapshot_hash(sim, first_new) == before
    assert q(sim, "SELECT count(*) FROM prices WHERE updated_at >= %s", first_new)[0][0] > 0
    assert (sim.s.store_a_dir / f"megamarket_{first_new:%Y%m%d}.json").exists()
    wp = pd.read_parquet(sim.s.truth_dir / "world_prices.parquet")
    assert wp["date"].max() == first_new


def test_scheduled_events_are_logged(sim):
    path = sim.s.hidden_events_path
    if not path.exists():
        pytest.skip("no scheduled events file")
    events = yaml.safe_load(path.read_text())["events"]
    last = max(date.fromisoformat(str(e["date"])) for e in events)
    while read_clock(sim.s.clock_path) <= last:
        sim.next_day()
    log = pd.read_parquet(sim.s.truth_dir / "chaos_log.parquet")
    logged = log.set_index("event_id")
    for e in events:
        assert str(e["id"]) in logged.index
        assert logged.loc[str(e["id"]), "type"] == e["type"]
        assert json.loads(logged.loc[str(e["id"]), "details"]) == e["details"]
