"""Canonical products and per-store assortments with store-specific product ids."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from simulator.config.settings import HORIZON_START, SEED_PRODUCTS_PATH, STORES
from simulator.world.rng import rng

# Assortment share is drawn per store from a range a bit narrower than the spec's 60-80%, so the realised
# share (a binomial draw per product) stays inside 60-80% with margin.
ASSORTMENT_SHARE = (0.62, 0.78)
# SKU prefix and number of digits; store C uses its Postgres SERIAL id instead.
SKU_FORMAT = {"A": ("MM-", 6), "B": ("UA-", 5)}


def load_products(path: Path = SEED_PRODUCTS_PATH) -> pd.DataFrame:
    """Canonical products (the `products_master` ground truth), ordered by master_id."""
    cols = ["master_id", "barcode", "name", "brand", "category_group"]
    return pd.read_parquet(path, columns=cols).sort_values("master_id").reset_index(drop=True)


def assortment_mask(seed: int, store: str, master_ids: pd.Series) -> np.ndarray:
    """Boolean mask of products the store sells. Fixed over the whole horizon.

    Each product's membership is its own draw, so the result for one product never depends on the others.
    """
    share = rng(seed, "assortment-share", store).uniform(*ASSORTMENT_SHARE)
    return np.array([rng(seed, "assortment", store, m).random() < share for m in master_ids])


def build_store_map(seed: int, products: pd.DataFrame) -> pd.DataFrame:
    """(store, store_product_id, master_id, valid_from, valid_to) for every product a store sells.

    A/B SKU numbers are a seeded sample without replacement, so they look arbitrary but never collide.
    C ids are 1..n in master_id order, matching the explicit ids written to its `products` table.
    """
    frames = []
    for store in STORES:
        sold = products.loc[assortment_mask(seed, store, products["master_id"]), "master_id"].reset_index(drop=True)
        if store in SKU_FORMAT:
            prefix, digits = SKU_FORMAT[store]
            numbers = rng(seed, "sku", store).choice(10**digits - 1, size=len(sold), replace=False) + 1
            ids = [f"{prefix}{n:0{digits}d}" for n in numbers]
        else:
            ids = [str(i) for i in range(1, len(sold) + 1)]
        frames.append(pd.DataFrame({"store": store, "store_product_id": ids, "master_id": sold}))
    out = pd.concat(frames, ignore_index=True)
    out["valid_from"] = pd.Timestamp(HORIZON_START)
    out["valid_to"] = pd.NaT  # assortments are fixed over the horizon
    return out
