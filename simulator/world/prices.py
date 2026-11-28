"""True prices, campaigns and stock for every (product, store) over the fixed simulation horizon.

Each (product, store) path is planned once over HORIZON_START..HORIZON_END from its own generator, and a
day is read by slicing that path. A day's values are therefore a pure function of (seed, product, store,
date): computing one day alone gives the same result as computing it within any range.

All prices are integer kuruş (TRY, VAT included) to avoid float rounding in store outputs.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from simulator.config.settings import HORIZON_END, HORIZON_START, STORE_LEVEL, STORES
from simulator.world.catalog import assortment_mask
from simulator.world.rng import rng

HORIZON_DAYS = (HORIZON_END - HORIZON_START).days + 1

# Base shelf price in TL as of HORIZON_START, per category group.
BASE_PRICE_TL = {"gida": (15, 250), "icecek": (10, 120), "temizlik": (30, 400), "kisisel_bakim": (25, 350)}
STORE_FACTOR_SPREAD = 0.05
MONTHLY_INFLATION = 0.025
DAYS_PER_MONTH = 30.44
STEP_GAP_DAYS = (21, 42)           # 3-6 weeks between price increases
STEP_NOISE_SD = 0.01               # step sizes vary around the inflation-implied size
CAMPAIGN_DAYS = (7, 14)
CAMPAIGN_DISCOUNT = (0.10, 0.30)
# Mean gap 95 days vs mean campaign 10.5 days -> ~10% of days on campaign.
CAMPAIGN_GAP_DAYS = (40, 150)
OUT_OF_STOCK_DAYS = (2, 5)
# Mean gap 65 days vs mean spell 3.5 days -> ~95% of days in stock.
OUT_OF_STOCK_GAP_DAYS = (30, 100)
STOCK_QTY = (1, 200)
# Realistic shelf price endings (kuruş) and how common they are.
ENDINGS = np.array([90, 95, 99, 50, 0])
ENDING_WEIGHTS = np.array([0.3, 0.2, 0.3, 0.1, 0.1])


def day_index(d: date) -> int:
    i = (d - HORIZON_START).days
    if not 0 <= i < HORIZON_DAYS:
        raise ValueError(f"{d} is outside the simulation horizon {HORIZON_START}..{HORIZON_END}")
    return i


def shelf_kurus(tl: np.ndarray, ending: np.ndarray | int) -> np.ndarray:
    """Round a TL amount down to whole lira and apply a shelf ending, e.g. 45.37 TL + 90 -> 4590 kuruş."""
    return np.floor(tl).astype(np.int64) * 100 + ending


def campaign_kurus(price: np.ndarray, discount: float) -> np.ndarray:
    """Shelf-rounded campaign price closest to price * (1 - discount) whose real discount stays in range.

    Plain rounding distorts the discount on cheap items (9.90 TL at 10% off -> 8.99 TL = 9.2%). Candidates
    one lira around the target, with every allowed ending, always include one inside the 10-30% band
    because the band is wider than the largest gap between shelf endings.
    """
    target = price * (1 - discount)
    lira = np.floor(target / 100).astype(np.int64)[:, None] + np.array([-1, 0, 1])
    cand = (lira[:, :, None] * 100 + ENDINGS).reshape(len(price), -1)
    real = 1 - cand / price[:, None]
    ok = (real >= CAMPAIGN_DISCOUNT[0]) & (real <= CAMPAIGN_DISCOUNT[1])
    dist = np.where(ok, np.abs(cand - target[:, None]), np.inf)
    return cand[np.arange(len(price)), dist.argmin(axis=1)]


def base_price_tl(seed: int, master_id: str, group: str) -> float:
    """Underlying product price shared by all stores before store level and per-store factor."""
    return float(rng(seed, "base-price", master_id).uniform(*BASE_PRICE_TL[group]))


def plan_path(seed: int, master_id: str, group: str, store: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Plan one (product, store) over the horizon.

    Returns (price, campaign_price, stock_qty) arrays of length HORIZON_DAYS; campaign_price is 0 on days
    without a campaign and stock_qty is 0 on out-of-stock days.
    """
    r = rng(seed, "path", master_id, store)
    level = base_price_tl(seed, master_id, group) * STORE_LEVEL[store] * (1 + r.uniform(-1, 1) * STORE_FACTOR_SPREAD)

    # Sticky prices with step increases; each step compensates the inflation since the previous step.
    price = np.empty(HORIZON_DAYS, dtype=np.int64)
    start, t = 0, int(r.integers(0, STEP_GAP_DAYS[1] + 1))
    while start < HORIZON_DAYS:
        end = min(t, HORIZON_DAYS)
        price[start:end] = shelf_kurus(level, r.choice(ENDINGS, p=ENDING_WEIGHTS))
        if t >= HORIZON_DAYS:
            break
        level *= (1 + MONTHLY_INFLATION) ** ((t - start) / DAYS_PER_MONTH) * r.lognormal(0, STEP_NOISE_SD)
        start, t = t, t + int(r.integers(STEP_GAP_DAYS[0], STEP_GAP_DAYS[1] + 1))

    campaign = np.zeros(HORIZON_DAYS, dtype=np.int64)
    t = int(r.integers(0, CAMPAIGN_GAP_DAYS[1]))
    while t < HORIZON_DAYS:
        dur = int(r.integers(CAMPAIGN_DAYS[0], CAMPAIGN_DAYS[1] + 1))
        discount = r.uniform(*CAMPAIGN_DISCOUNT)
        window = slice(t, min(t + dur, HORIZON_DAYS))
        campaign[window] = campaign_kurus(price[window], discount)
        t += dur + int(r.integers(CAMPAIGN_GAP_DAYS[0], CAMPAIGN_GAP_DAYS[1] + 1))

    in_stock = np.ones(HORIZON_DAYS, dtype=bool)
    t = int(r.integers(0, OUT_OF_STOCK_GAP_DAYS[1]))
    while t < HORIZON_DAYS:
        dur = int(r.integers(OUT_OF_STOCK_DAYS[0], OUT_OF_STOCK_DAYS[1] + 1))
        in_stock[t:t + dur] = False
        t += dur + int(r.integers(OUT_OF_STOCK_GAP_DAYS[0], OUT_OF_STOCK_GAP_DAYS[1] + 1))
    qty = r.integers(STOCK_QTY[0], STOCK_QTY[1] + 1, size=HORIZON_DAYS) * in_stock

    return price, campaign, qty


class World:
    """Ground-truth world: which store sells what, and the true daily price, campaign and stock."""

    def __init__(self, seed: int, products: pd.DataFrame):
        self.seed = seed
        self.products = products
        self._paths: dict[str, tuple[pd.DataFrame, np.ndarray, np.ndarray, np.ndarray]] = {}

    def _store(self, store: str) -> tuple[pd.DataFrame, np.ndarray, np.ndarray, np.ndarray]:
        """Sold products of a store plus their (n, HORIZON_DAYS) price/campaign/qty matrices, cached."""
        if store not in self._paths:
            sold = self.products[assortment_mask(self.seed, store, self.products["master_id"])].reset_index(drop=True)
            paths = [plan_path(self.seed, m, g, store) for m, g in zip(sold["master_id"], sold["category_group"])]
            self._paths[store] = (sold, *(np.stack(a) for a in zip(*paths)))
        return self._paths[store]

    def sold(self, store: str) -> pd.DataFrame:
        """Products the store sells, in master_id order (the row order of every per-store matrix)."""
        return self._store(store)[0]

    def price_matrix(self, store: str) -> np.ndarray:
        return self._store(store)[1]

    def day(self, store: str, d: date) -> pd.DataFrame:
        """True state of every product the store sells on day d."""
        return self.range(store, d, d)

    def range(self, store: str, start: date, end: date) -> pd.DataFrame:
        """True state for days start..end inclusive: master_id, store, date, price/campaign kuruş, stock_qty."""
        sold, price, campaign, qty = self._store(store)
        i, j = day_index(start), day_index(end) + 1
        days = pd.date_range(start, end, freq="D")
        n = len(sold)
        camp = campaign[:, i:j].ravel()
        return pd.DataFrame({
            "master_id": np.repeat(sold["master_id"].to_numpy(), j - i),
            "store": store,
            "date": np.tile(days.date, n),
            "price_kurus": price[:, i:j].ravel(),
            "campaign_price_kurus": pd.Series(camp, dtype="Int64").mask(camp == 0),
            "stock_qty": qty[:, i:j].ravel(),
        })

    def all_stores(self, start: date, end: date) -> pd.DataFrame:
        return pd.concat([self.range(s, start, end) for s in STORES], ignore_index=True)
