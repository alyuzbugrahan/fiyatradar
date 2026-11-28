from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from simulator.config.settings import BACKFILL_END, BACKFILL_START, STORE_LEVEL, STORES
from simulator.world.catalog import build_store_map
from simulator.world.prices import BASE_PRICE_TL, ENDINGS, STEP_GAP_DAYS, World
from simulator.world.rng import rng
from simulator.world.truth import write_truth


@pytest.fixture(scope="module")
def backfill(world) -> pd.DataFrame:
    return world.all_stores(BACKFILL_START, BACKFILL_END)


def test_rng_is_keyed_and_stable():
    assert rng(42, "x", "P1").random() == rng(42, "x", "P1").random()
    assert rng(42, "x", "P1").random() != rng(42, "x", "P2").random()


def test_day_is_independent_of_range_and_instance(products, world):
    d = date(2026, 9, 3)
    alone = World(42, products).day("B", d)
    within = world.range("B", d - timedelta(days=30), d + timedelta(days=30))
    within = within[within["date"] == d].reset_index(drop=True)
    pd.testing.assert_frame_equal(alone, within)
    assert not World(43, products).day("B", d).equals(alone)


def test_assortment_share_and_overlap(products):
    m = build_store_map(42, products)
    sets = {s: set(m.loc[m["store"] == s, "master_id"]) for s in STORES}
    for s in STORES:
        assert 0.60 <= len(sets[s]) / len(products) <= 0.80
    assert len({frozenset(v) for v in sets.values()}) == 3
    assert m.groupby("store")["store_product_id"].apply(lambda x: x.is_unique).all()


def test_campaigns(backfill):
    c = backfill["campaign_price_kurus"].notna()
    assert 0.07 <= c.mean() <= 0.13
    camp, price = backfill.loc[c, "campaign_price_kurus"], backfill.loc[c, "price_kurus"]
    assert (camp < price).all()
    discount = 1 - camp / price
    assert discount.min() >= 0.10 - 1e-9 and discount.max() <= 0.30 + 1e-9


def test_stock(backfill):
    assert 0.93 <= (backfill["stock_qty"] > 0).mean() <= 0.97


def test_shelf_endings(backfill):
    assert set(backfill["price_kurus"] % 100) <= set(ENDINGS)
    assert set(backfill["campaign_price_kurus"].dropna() % 100) <= set(ENDINGS)


def test_inflation_and_sticky_steps(backfill):
    first = backfill[backfill["date"] == BACKFILL_START].set_index(["master_id", "store"])["price_kurus"]
    last = backfill[backfill["date"] == BACKFILL_END].set_index(["master_id", "store"])["price_kurus"]
    expected = 1.025 ** ((BACKFILL_END - BACKFILL_START).days / 30.44)
    assert abs((last / first).mean() - expected) < 0.03

    one = backfill[(backfill["store"] == "A") & (backfill["master_id"] == first.index[0][0])]
    change_days = np.flatnonzero(np.diff(one["price_kurus"].to_numpy()) != 0)
    assert (np.diff(change_days) >= STEP_GAP_DAYS[0]).all()


def test_base_price_ranges(products, world):
    day0 = world.all_stores(date(2026, 1, 1), date(2026, 1, 1)).merge(products, on="master_id")
    for group, (lo, hi) in BASE_PRICE_TL.items():
        g = day0[day0["category_group"] == group]
        level = g["store"].map(STORE_LEVEL)
        assert (g["price_kurus"] / 100 >= np.floor(lo * level * 0.95)).all()
        assert (g["price_kurus"] / 100 <= hi * level * 1.05 + 1).all()


def test_write_truth(settings, products, world):
    end = BACKFILL_START + timedelta(days=2)
    write_truth(settings, world, build_store_map(42, products), end)
    wp = pd.read_parquet(settings.truth_dir / "world_prices.parquet")
    assert set(wp["date"]) == {BACKFILL_START + timedelta(days=i) for i in range(3)}
    assert {"master_id", "store", "date", "price_kurus", "campaign_price_kurus", "stock_qty"} <= set(wp.columns)
    for f in ("products_master", "store_product_map"):
        assert (settings.truth_dir / f"{f}.parquet").exists()
