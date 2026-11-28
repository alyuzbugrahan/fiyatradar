"""Build `simulator/seed/products.parquet` from the Open Food Facts family of databases.

Food and beverages come from Open Food Facts through its search-a-licious API (the classic `search.pl`
endpoint times out on deep pages). Open Food Facts has almost no cleaning or personal-care products, so
those come from its sister projects (Open Beauty Facts, Open Products Facts) via their `search.pl` API.
Open data has almost no cleaning products tagged as sold in Turkey, so that group is filled by brand:
international and Turkish cleaning brands that are on Turkish shelves, without a country filter.
The output is committed so that generation never depends on the live API.

Usage: uv run python -m simulator.scripts.fetch_products
"""

from __future__ import annotations

import html
import json
import logging
import re
import time
import unicodedata
from urllib.parse import urlparse

import httpx
import pandas as pd

from simulator.config.settings import SEED_PRODUCTS_PATH, load_settings

log = logging.getLogger("fetch_products")

PAGE_SIZE = 100
# OFF asks clients to stay at or below ~10 search requests per minute.
REQUEST_INTERVAL_S = 6.5
MAX_ATTEMPTS = 6
MAX_PAGES_PER_SOURCE = 40
TARGET_TOTAL = 1000
CACHE_DIR = SEED_PRODUCTS_PATH.parent / ".off_cache"
# Food dominates the source data; quotas keep the non-food groups visible. Unused quota flows back to the pool.
QUOTAS = {"gida": 550, "icecek": 200, "kisisel_bakim": 150, "temizlik": 100}

TURKEY = ("countries", "turkey")
# OFF brand tags (slugified). International brands sold in Turkey, then Turkish brands.
CLEANING_BRANDS = (
    "fairy", "ariel", "persil", "omo", "domestos", "cif", "finish", "pril", "vanish", "calgon",
    "bingo", "abc", "yumos", "asperox", "peros", "marc", "familia", "selpak",
)
# Cap per brand within a group so a few large brands (or one brand's colour range) cannot dominate it.
MAX_PER_BRAND = 12

CLEANING_HINTS = ("clean", "deterg", "laundry", "dishwash", "household", "bleach", "softener")
# Supplements fit none of the four groups (the beauty DB in particular carries some).
SUPPLEMENT_HINTS = ("supplement", "vitamin")
CARE_HINTS = ("shampoo", "toothpaste", "soap", "deodorant", "cosmetic", "hygiene", "shower", "skin-care", "hair")


def is_valid_ean13(code: str) -> bool:
    if not re.fullmatch(r"\d{13}", code or ""):
        return False
    digits = [int(c) for c in code]
    check = (10 - sum(d * (3 if i % 2 else 1) for i, d in enumerate(digits[:12])) % 10) % 10
    return check == digits[12]


def map_group(tags: list[str], is_food_db: bool, is_beauty_db: bool) -> str | None:
    """Map OFF category tags (plus the source database) to one of the four FiyatRadar groups."""
    joined = " ".join(tags).lower()
    if any(h in joined for h in SUPPLEMENT_HINTS):
        return None
    # Beauty DB first: its "face-cleansers" etc. would otherwise match the cleaning hints.
    if is_beauty_db:
        return "kisisel_bakim"
    if any(h in joined for h in CLEANING_HINTS):
        return "temizlik"
    if any(h in joined for h in CARE_HINTS):
        return "kisisel_bakim"
    if not is_food_db or not tags:
        return None
    # Exact tag: the OFF root "en:plant-based-foods-and-beverages" would otherwise match food as beverage.
    return "icecek" if "en:beverages" in tags else "gida"


def clean_record(p: dict, source: str, untagged_group: str | None = None) -> dict | None:
    """Normalise one API product (either API flavour) into a seed row, or None if it is unusable.

    `untagged_group` is used for products without category tags when the query itself implies the group
    (e.g. a cleaning-brand search).
    """
    code = str(p.get("code", "")).strip()
    name = " ".join(html.unescape(p.get("product_name_tr") or p.get("product_name") or "").split())
    brands = p.get("brands") or ""
    first_brand = (brands[0] if isinstance(brands, list) and brands else str(brands).split(",")[0]).strip()
    brand = re.sub(r"^[a-z]{2}:", "", first_brand)  # search-a-licious prefixes brands with a language code
    if not (is_valid_ean13(code) and name and brand) or len(name) > 80:
        return None
    tags = p.get("categories_tags") or p.get("categories") or []
    group = map_group(list(tags), "openfoodfacts" in source, "openbeautyfacts" in source)
    if group is None and not tags:
        group = untagged_group
    if group is None:
        return None
    quantity = " ".join((p.get("quantity") or "").split())
    if quantity and quantity.lower() not in name.lower():
        name = f"{name} {quantity}"
    return {"barcode": code, "name": name, "brand": brand, "category_group": group, "source": source}


def _request(base_url: str, page: int, tag: tuple[str, str]) -> tuple[str, dict, str]:
    """Return (url, params, result key) for one page of either API flavour, filtered by one (tagtype, tag)."""
    if "search.openfoodfacts" in base_url:
        # search-a-licious is only used for the Turkey food query.
        return f"{base_url}/search", {
            "q": 'countries:"en:turkey"',
            "page_size": PAGE_SIZE,
            "page": page,
            "fields": "code,product_name,product_name_tr,brands,categories,quantity",
        }, "hits"
    return f"{base_url}/cgi/search.pl", {
        "action": "process",
        "tagtype_0": tag[0],
        "tag_contains_0": "contains",
        "tag_0": tag[1],
        "page_size": PAGE_SIZE,
        "page": page,
        "json": 1,
        "fields": "code,product_name,product_name_tr,brands,categories_tags,quantity",
    }, "products"


def get_page(client: httpx.Client, base_url: str, page: int, tag: tuple[str, str]) -> list[dict] | None:
    """Fetch one search page, cached on disk so an interrupted run resumes without re-requesting pages.

    Returns None when the API refuses deeper pagination.
    """
    cache = CACHE_DIR / urlparse(base_url).netloc / f"{tag[0]}-{tag[1].replace(':', '_')}" / f"page_{page:03d}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    url, params, key = _request(base_url, page, tag)
    for attempt in range(MAX_ATTEMPTS):
        time.sleep(REQUEST_INTERVAL_S)
        resp = client.get(url, params=params)
        if resp.status_code == 200 and resp.headers.get("content-type", "").startswith("application/json"):
            products = resp.json().get(key, [])
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(products))
            return products
        if resp.status_code in (401, 403):
            # Anonymous clients may not page this deep; treat it as the end of this source.
            log.warning("%s page %d: HTTP %s, stopping this source", base_url, page, resp.status_code)
            return None
        # Back off well beyond the limiter window; short retries only keep the client throttled.
        wait = int(resp.headers.get("Retry-After", 0)) or min(60 * (attempt + 1), 300)
        log.warning("%s page %d: HTTP %s, retry %d/%d in %ds",
                    base_url, page, resp.status_code, attempt + 1, MAX_ATTEMPTS, wait)
        time.sleep(wait)
    raise RuntimeError(f"{base_url} page {page} kept failing; re-run later (fetched pages are cached)")


def fetch_source(
    client: httpx.Client,
    base_url: str,
    tag: tuple[str, str] = TURKEY,
    target: int = TARGET_TOTAL,
    untagged_group: str | None = None,
) -> list[dict]:
    """Page through one source until it runs out or `target` valid rows are collected."""
    rows: list[dict] = []
    for page in range(1, MAX_PAGES_PER_SOURCE + 1):
        products = get_page(client, base_url, page, tag)
        if products is None:
            break
        rows += [r for p in products if (r := clean_record(p, base_url, untagged_group))]
        log.info("%s page %d: %d products, %d valid so far", base_url, page, len(products), len(rows))
        if len(products) < PAGE_SIZE or len(rows) >= target:
            break
    return rows


def fetch_cleaning_brands(client: httpx.Client, base_url: str) -> list[dict]:
    """Fetch cleaning products brand by brand, interleaved so every brand is represented before any repeats."""
    per_brand = []
    for b in CLEANING_BRANDS:
        rows = fetch_source(client, base_url, ("brands", b), MAX_PER_BRAND, untagged_group="temizlik")
        per_brand.append([r for r in rows if r["category_group"] == "temizlik"][:MAX_PER_BRAND])
        log.info("cleaning brand %s: %d products", b, len(per_brand[-1]))
    return [r for rank in range(MAX_PER_BRAND) for rows in per_brand if rank < len(rows) for r in [rows[rank]]]


def turkish_lower(s: str) -> str:
    # Python's lower() maps "İ" to "i" + combining dot and "I" to "i"; Turkish needs İ→i and I→ı.
    return s.replace("İ", "i").replace("I", "ı").lower()


def turkish_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def brand_key(brand: str) -> str:
    """Grouping key for brand spellings: Turkish lowercase, accents stripped, ı folded to i.

    Folding ı→i keeps ASCII-uppercase spellings of foreign brands (NIVEA → nıvea) together with "Nivea".
    """
    s = unicodedata.normalize("NFKD", turkish_lower(brand))
    return "".join(c for c in s if not unicodedata.combining(c)).replace("ı", "i").strip()


def is_mixed_case(s: str) -> bool:
    letters = [c for c in s if c.isalpha()]
    return any(c.isupper() for c in letters) and any(c.islower() for c in letters)


def turkish_title(s: str) -> str:
    """Capitalise the first letter of every word with Turkish casing rules, lowercase the rest."""
    def word(w: str) -> str:
        i = next((k for k, c in enumerate(w) if c.isalpha()), None)
        return w if i is None else w[:i] + turkish_upper(w[i]) + turkish_lower(w[i + 1:])
    return " ".join(word(w) for w in s.split(" "))


def pick_display(counts: pd.Series) -> str:
    """Choose the display spelling from {spelling: frequency} of one brand key.

    Most frequent spelling wins, unless it is tied or entirely lower/upper case: then the most frequent
    mixed-case spelling is used, and without one the winner is title-cased with Turkish rules.
    """
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    winner, top = ranked[0]
    tied = len(ranked) > 1 and ranked[1][1] == top
    if not tied and is_mixed_case(winner):
        return winner
    mixed = [spelling for spelling, _ in ranked if is_mixed_case(spelling)]
    return mixed[0] if mixed else turkish_title(winner)


def normalise_brands(brands: pd.Series) -> pd.Series:
    """Replace every brand spelling by the display spelling of its key."""
    keys = brands.map(brand_key)
    display = brands.groupby(keys).agg(lambda g: pick_display(g.value_counts()))
    return keys.map(display)


def tidy_cleaning_name(name: str, brand: str) -> str | None:
    """Prefix the brand when the name lacks it; None if fewer than two words remain besides the brand.

    Cleaning names come from foreign databases and are often bare ("Soap", "FAIRY 800").
    """
    words = name.split()
    n = len(brand.split())
    starts_with_brand = brand_key(" ".join(words[:n])) == brand_key(brand)
    rest = words[n:] if starts_with_brand else words
    if len(rest) < 2:
        return None
    return name if starts_with_brand else f"{brand} {name}"


def select(df: pd.DataFrame) -> pd.DataFrame:
    """Pick up to TARGET_TOTAL products, honouring group quotas and the per-brand cap, in API result order."""
    df = df.drop_duplicates("barcode").reset_index(drop=True)
    df["brand"] = normalise_brands(df["brand"])
    cleaning = df["category_group"] == "temizlik"
    df.loc[cleaning, "name"] = [
        tidy_cleaning_name(n, b) for n, b in zip(df.loc[cleaning, "name"], df.loc[cleaning, "brand"])
    ]
    df = df[df["name"].notna()]
    df = df[df.groupby(["category_group", "brand"]).cumcount() < MAX_PER_BRAND]
    picked = pd.concat([g.head(QUOTAS[name]) for name, g in df.groupby("category_group", sort=False)])
    rest = df.drop(picked.index).head(max(0, TARGET_TOTAL - len(picked)))
    out = pd.concat([picked, rest]).sort_values("barcode").reset_index(drop=True)
    out.insert(0, "master_id", [f"P{i:05d}" for i in range(1, len(out) + 1)])
    return out


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    s = load_settings()
    with httpx.Client(headers={"User-Agent": s.off_user_agent}, timeout=60, follow_redirects=True) as client:
        rows = fetch_source(client, s.off_search_url)
        for base in s.off_sister_urls:
            rows += fetch_source(client, base)
        rows += fetch_cleaning_brands(client, s.off_cleaning_url)
    df = select(pd.DataFrame(rows))
    SEED_PRODUCTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(SEED_PRODUCTS_PATH, index=False)
    log.info("wrote %d products to %s", len(df), SEED_PRODUCTS_PATH)
    log.info("group distribution: %s", df["category_group"].value_counts().to_dict())
    for group, g in df.groupby("category_group"):
        log.info("%s: %d brands, top: %s", group, g["brand"].nunique(), g["brand"].value_counts().head(10).to_dict())


if __name__ == "__main__":
    main()
