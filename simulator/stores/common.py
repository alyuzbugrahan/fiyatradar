"""What a store's own system holds on a given day: true state plus row-level chaos, keyed by store id."""

from __future__ import annotations

from datetime import date

import pandas as pd

from simulator.world.chaos.public import PublicChaos, corrupt_price
from simulator.world.prices import World, day_index

CATEGORY_LABEL = {"gida": "Gıda", "icecek": "İçecek", "temizlik": "Temizlik", "kisisel_bakim": "Kişisel Bakım"}


def store_day(world: World, chaos: PublicChaos, store: str, d: date) -> pd.DataFrame:
    """Rows of one store on day d with store_product_id, product attributes and the observed price.

    `true_price_kurus` keeps the correct value; `price_kurus` carries any bad-price corruption.
    """
    df = world.day(store, d)
    skus = chaos.skus(store)
    if len(skus) != len(df):
        raise AssertionError(f"store map and world disagree on store {store}'s assortment")
    df["store_product_id"] = skus
    df = df.merge(world.products, on="master_id", how="left", validate="one_to_one")
    df["true_price_kurus"] = df["price_kurus"]
    df["price_kurus"] = corrupt_price(df["price_kurus"].to_numpy(), chaos.bad_kinds(store)[:, day_index(d)])
    return df
