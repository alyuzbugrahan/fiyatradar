"""Public chaos calendar (spec §5): what goes wrong in each store, where and when.

Everything is seeded and derived per entity, like the world model, so chaos on a day is a pure function
of (seed, entity, store, date). Ground truth stays correct; chaos only changes store outputs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd

from simulator.config.settings import BACKFILL_END, BACKFILL_START, LOCAL_TZ, STORES
from simulator.world.prices import HORIZON_DAYS, World, day_index
from simulator.world.rng import hash_to_int, rng
from simulator.world.text import strip_turkish, turkish_lower, turkish_upper

# --- Store B file-level events -------------------------------------------------------------------
SCHEMA_CHANGE_FROM = date(2026, 8, 30)        # B gains the `indirim_orani` column
MISSING_FILE_DAYS = {date(2026, 7, 15)}       # never delivered
LATE_FILES = {date(2026, 10, 10): date(2026, 10, 11)}  # day -> batch it is delivered with

# --- Row-level bad prices (A, B, C) --------------------------------------------------------------
BAD_PRICE_RATE = 0.003
BAD_PRICE_KINDS = ("zero", "negative", "x100", "div100")

# --- Store C ------------------------------------------------------------------------------------
BARCODE_OVERWRITE_DAY = date(2026, 9, 28)
BARCODE_OVERWRITE_COUNT = 5
C_NULL_BARCODE_RATE = 0.05

# --- Store B names ------------------------------------------------------------------------------
B_RENAME_RATE = 0.10

# --- Store A transport (applied by the API itself, logged once) -----------------------------------
A_TRANSPORT_EVENTS = ("api_error", "rate_limit")


@dataclass
class Event:
    event_id: str
    store: str
    date: date
    type: str
    store_product_id: str | None = None
    details: dict = field(default_factory=dict)


def corrupt_price(kurus: np.ndarray, kind: np.ndarray) -> np.ndarray:
    """Apply bad-price kinds (0 = none, 1..4 = BAD_PRICE_KINDS) to integer kuruş prices."""
    return np.select(
        [kind == 1, kind == 2, kind == 3, kind == 4],
        [np.zeros_like(kurus), -kurus, kurus * 100, kurus // 100],
        default=kurus,
    )


def random_ean13(r: np.random.Generator) -> str:
    """Valid EAN-13 with the Turkish GS1 prefix 869."""
    body = "869" + "".join(str(x) for x in r.integers(0, 10, size=9))
    check = (10 - sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(body)) % 10) % 10
    return body + str(check)


# --- Name variations ------------------------------------------------------------------------------
_QTY = re.compile(r"(\d+(?:[.,]\d+)?)\s*(litre|liter|lt|l|ml|kg|gr|g)\b", re.IGNORECASE)


def _num(x: float) -> str:
    return f"{x:g}".replace(".", ",")


def _unit_variant(value: float, unit: str, r: np.random.Generator) -> str:
    unit = unit.lower()
    if unit in ("l", "lt", "litre", "liter", "ml"):
        ml = value * 1000 if unit != "ml" else value
        litres = ml / 1000
        options = [f"{_num(litres)}L", f"{_num(litres)} LT", f"{_num(litres)}lt", f"{_num(ml)} ml", f"{_num(ml)}ml"]
    else:
        g = value * 1000 if unit == "kg" else value
        options = [f"{_num(g)}g", f"{_num(g)} GR", f"{_num(g)} gr", f"{_num(g / 1000)} kg", f"{_num(g / 1000)}KG"]
    return options[int(r.integers(len(options)))]


def vary_name(name: str, brand: str, r: np.random.Generator) -> str:
    """Store B style free-text variant of a canonical product name."""
    s = _QTY.sub(lambda m: _unit_variant(float(m.group(1).replace(",", ".")), m.group(2), r), name)
    words = s.split()
    if len(words) > 2 and r.random() < 0.3:
        n = len(brand.split())
        if turkish_lower(" ".join(words[:n])) == turkish_lower(brand):
            words = words[n:] + words[:n]            # brand moved to the end
        else:
            k = int(r.integers(len(words) - 1))
            words[k], words[k + 1] = words[k + 1], words[k]
    s = " ".join(words)
    case = r.choice(["keep", "lower", "upper", "title"], p=[0.4, 0.2, 0.2, 0.2])
    if case == "lower":
        s = turkish_lower(s)
    elif case == "upper":
        s = turkish_upper(s)
    elif case == "title":
        s = " ".join(w[:1].upper() + turkish_lower(w[1:]) for w in s.split())
    if r.random() < 0.35:
        s = strip_turkish(s)
    if r.random() < 0.08:
        candidates = [i for i, w in enumerate(s.split()) if len(w) >= 5 and w.isalpha()]
        if candidates:
            ws = s.split()
            i = candidates[int(r.integers(len(candidates)))]
            j = int(r.integers(1, len(ws[i]) - 2))
            ws[i] = ws[i][:j] + ws[i][j + 1] + ws[i][j] + ws[i][j + 2:]  # swap two adjacent letters
            s = " ".join(ws)
    return s


class PublicChaos:
    """The public chaos calendar for one seed."""

    def __init__(self, seed: int, world: World, store_map: pd.DataFrame):
        self.seed = seed
        self.world = world
        self.store_map = store_map
        self._bad: dict[str, np.ndarray] = {}
        self._b_names: pd.DataFrame | None = None

    # -- bad prices ---------------------------------------------------------------------------------
    def bad_kinds(self, store: str) -> np.ndarray:
        """(n_store_products, horizon_days) matrix of bad-price kinds, 0 = clean. Row order = store_map order."""
        if store not in self._bad:
            skus = self.skus(store)
            rows = []
            for sku in skus:
                r = rng(self.seed, "bad-price", store, sku)
                hit = r.random(HORIZON_DAYS) < BAD_PRICE_RATE
                rows.append(np.where(hit, r.integers(1, len(BAD_PRICE_KINDS) + 1, HORIZON_DAYS), 0))
            self._bad[store] = np.array(rows, dtype=np.int8).reshape(len(skus), HORIZON_DAYS)
        return self._bad[store]

    def skus(self, store: str) -> np.ndarray:
        return self.store_map.loc[self.store_map["store"] == store, "store_product_id"].to_numpy()

    def bad_price_events(self, store: str, start: date, end: date) -> list[Event]:
        i, j = day_index(start), day_index(end) + 1
        kinds = self.bad_kinds(store)[:, i:j]
        price = self.world.price_matrix(store)[:, i:j]
        skus = self.skus(store)
        events = []
        for r, c in zip(*np.nonzero(kinds)):
            d = start + timedelta(days=int(c))
            orig = int(price[r, c])
            bad = int(corrupt_price(np.array([orig]), np.array([kinds[r, c]]))[0])
            events.append(Event(
                f"bad_price:{store}:{d}:{skus[r]}", store, d, "bad_price", skus[r],
                {"kind": BAD_PRICE_KINDS[kinds[r, c] - 1], "original_kurus": orig, "corrupted_kurus": bad},
            ))
        return events

    # -- store B ------------------------------------------------------------------------------------
    def b_names(self) -> pd.DataFrame:
        """Per B SKU: initial variant name, optional rename day and renamed variant."""
        if self._b_names is None:
            m = self.store_map[self.store_map["store"] == "B"].merge(
                self.world.products[["master_id", "name", "brand"]], on="master_id")
            rows = []
            span = (BACKFILL_END - BACKFILL_START).days
            for sku, name, brand in zip(m["store_product_id"], m["name"], m["brand"]):
                first = vary_name(name, brand, rng(self.seed, "b-name", sku, 0))
                rename_day, second = None, None
                r = rng(self.seed, "b-rename", sku)
                if r.random() < B_RENAME_RATE:
                    rename_day = BACKFILL_START + timedelta(days=int(r.integers(1, span + 1)))
                    for k in range(1, 6):  # a variant can coincide with the old one; try a few
                        second = vary_name(name, brand, rng(self.seed, "b-name", sku, k))
                        if second != first:
                            break
                rows.append((sku, name, first, rename_day, second))
            self._b_names = pd.DataFrame(rows, columns=["store_product_id", "canonical", "name0", "rename_day", "name1"])
        return self._b_names

    def b_name_on(self, d: date) -> pd.Series:
        """B display name per SKU on day d (index = store_product_id)."""
        n = self.b_names().set_index("store_product_id")
        renamed = n["rename_day"].notna() & (n["rename_day"] <= d)
        return n["name1"].where(renamed, n["name0"])

    @staticmethod
    def b_delivers(d: date) -> list[date]:
        """Snapshot days whose B file is delivered in day d's batch."""
        own = [] if d in MISSING_FILE_DAYS or d in LATE_FILES else [d]
        return own + [late for late, batch in LATE_FILES.items() if batch == d]

    @staticmethod
    def b_has_discount_column(d: date) -> bool:
        return d >= SCHEMA_CHANGE_FROM

    # -- store C ------------------------------------------------------------------------------------
    def c_initial_barcodes(self) -> pd.Series:
        """C barcode per product_id before any overwrite; ~5% are NULL (None)."""
        m = self.store_map[self.store_map["store"] == "C"].merge(self.world.products[["master_id", "barcode"]], on="master_id")
        values = [
            None if rng(self.seed, "c-null-barcode", mid).random() < C_NULL_BARCODE_RATE else bc
            for mid, bc in zip(m["master_id"], m["barcode"])
        ]
        # dtype=object keeps None as None (NumPy/pandas would turn it into NaN, written as the text 'nan').
        return pd.Series(values, index=m["store_product_id"].astype(int).to_numpy(), dtype=object)

    def c_barcode_overwrites(self, d: date) -> list[tuple[int, str, str]]:
        """(product_id, old_barcode, new_barcode) applied on day d."""
        if d != BARCODE_OVERWRITE_DAY:
            return []
        barcodes = self.c_initial_barcodes().dropna()
        r = rng(self.seed, "c-barcode-overwrite")
        ids = sorted(r.choice(barcodes.index.to_numpy(), size=BARCODE_OVERWRITE_COUNT, replace=False))
        return [(int(i), barcodes[i], random_ean13(rng(self.seed, "c-new-barcode", int(i)))) for i in ids]

    # -- event log ----------------------------------------------------------------------------------
    def events(self, start: date, end: date) -> list[Event]:
        """Every public chaos event on days start..end."""
        ev: list[Event] = []
        days = [start + timedelta(days=k) for k in range((end - start).days + 1)]
        if start <= BACKFILL_START <= end:
            for t in A_TRANSPORT_EVENTS:
                ev.append(Event(f"{t}:A", "A", BACKFILL_START, t, None, {"scope": "continuous, every request"}))
            ev.append(Event("name_variation:C", "C", BACKFILL_START, "name_variation", None, {"rule": "uppercase"}))
            for _, row in self.b_names().iterrows():
                ev.append(Event(f"name_variation:B:{row.store_product_id}", "B", BACKFILL_START, "name_variation",
                                row.store_product_id, {"canonical": row.canonical, "variant": row.name0}))
        for d in days:
            if d == SCHEMA_CHANGE_FROM:
                ev.append(Event(f"schema_change:B:{d}", "B", d, "schema_change", None, {"added_column": "indirim_orani"}))
            if d in MISSING_FILE_DAYS:
                ev.append(Event(f"missing_file:B:{d}", "B", d, "missing_file"))
            if d in LATE_FILES:
                batch = LATE_FILES[d]
                ev.append(Event(f"late_file:B:{d}", "B", d, "late_file", None,
                                {"delivered_with": str(batch), "delivered_at": str(b_delivery_time(batch))}))
            for pid, old, new in self.c_barcode_overwrites(d):
                ev.append(Event(f"barcode_overwrite:C:{d}:{pid}", "C", d, "barcode_overwrite", str(pid),
                                {"old_barcode": old, "new_barcode": new}))
        names = self.b_names()
        for row in names[names["rename_day"].notna()].itertuples():
            if start <= row.rename_day <= end:
                ev.append(Event(f"name_change:B:{row.store_product_id}", "B", row.rename_day, "name_change",
                                row.store_product_id, {"old_name": row.name0, "new_name": row.name1}))
        for store in STORES:
            ev += self.bad_price_events(store, start, end)
        return ev


def b_delivery_time(batch_day: date) -> pd.Timestamp:
    """B files land at 02:00 Europe/Istanbul on the day after their batch day."""
    return pd.Timestamp(batch_day + timedelta(days=1)).replace(hour=2).tz_localize(LOCAL_TZ)


def seconds_of_day(*keys: object, lo_h: int = 0, hi_h: int = 24) -> int:
    """Seeded time of day in seconds within [lo_h, hi_h) hours."""
    return lo_h * 3600 + hash_to_int(*keys) % ((hi_h - lo_h) * 3600)
