# SPEC — T0: Store Source-System Simulator (FiyatRadar)

## 0. Context and scope

FiyatRadar is a (fictional) Turkish price-comparison platform. Partner stores send their prices in different ways. This repository will later contain a full data pipeline, but **this task builds only the simulator**: a local, reproducible stand-in for three external store systems.

- The simulator plays the role of the **outside world**. The pipeline (built later, NOT in this task) will treat it as a black box.
- **Do NOT build** any ingestion, storage, transformation or orchestration code. No Airflow, dbt, Iceberg, SeaweedFS in this task.
- Code, comments, README and commit messages in **English**.

Work in **plan mode first**: propose the plan (modules, files, data flow) and wait for approval before writing code.

## 1. Core design: world model + store adapters

```
(1) World model (ground truth)
    ~1,000 real products × days × 3 stores
    → "true" price, campaign, stock per product/store/day
    → chaos calendar (what goes wrong, where, when)

(2) Store adapters
    Read the world model → render each store's own format → inject chaos
    A: FastAPI (JSON)   B: daily CSV files   C: Postgres OLTP
```

### 1.1 Determinism (hard requirement)
- One global `SEED` (default `42`, from config).
- **Every value for a given day must be a pure function of `(SEED, entity, store, date)`**. Use per-entity/per-day RNGs derived from a stable hash (e.g. `numpy.random.default_rng(hash_to_int(SEED, product_id, store, date))`), never a single global RNG consumed sequentially.
- Consequence: generating 2026-09-03 today or next month yields identical data; adding new days never changes existing days.
- Price paths (step increases, campaigns, out-of-stock spells) are planned over a fixed horizon `2026-01-01 → 2027-12-31` per product/store, so any date in the horizon is computable independently.
- Transport-level randomness (API 500 errors, rate limiting) does NOT need to be deterministic.

### 1.2 Simulated clock
- Backfill range is **fixed**: `2026-06-01 → 2026-11-27` (180 days). Never relative to "today".
- A simulated clock is persisted in `simulator/state/clock.json` (`{"current_date": "2026-11-27"}` after backfill).
- `next-day` advances the clock by one day and makes that day's data available in all three stores. **Old days are never deleted** (history only grows).
- Store A must not serve dates after the simulated clock (return 404 with a clear message).

### 1.3 Ground truth isolation
Ground truth lives in `simulator/_truth/` and is **never part of a store's output**:
- `products_master.parquet` — canonical products (master_id, barcode, name, brand, category_group)
- `store_product_map.parquet` — (store, store_product_id, master_id, valid_from, valid_to)
- `world_prices.parquet` — true daily price, campaign price, stock per (master_id, store, date)
- `chaos_log.parquet` — every injected problem: event_id, store, date, type, store_product_id (if any), details (JSON: original value, corrupted value, etc.)

Add `simulator/_truth/` to `.gitignore` except a `README.md` stating: "Ground truth. Only tests and evaluation code may read this folder. Pipeline code must never read it."

## 2. Product catalog (real data)

- Source: **Open Food Facts**, products sold in Turkey (`countries_tags` contains `en:turkey`), with non-empty product name, brand and a valid EAN-13 barcode.
- Map OFF categories to 4 groups: `gida` (food), `icecek` (beverage), `temizlik` (cleaning), `kisisel_bakim` (personal care). Products that don't map are dropped.
- Target ~1,000 products (if fewer valid products exist, use what is available but at least ~600; log the final count and group distribution).
- Fetch with a script `simulator/scripts/fetch_products.py` using the OFF search API with pagination, a descriptive `User-Agent`, and polite rate limiting. Save to `simulator/seed/products.parquet` and **commit it**, so generation is reproducible offline and independent of future OFF changes.

## 3. Price dynamics (world model)

| Rule | Value |
|---|---|
| Base price | Uniform per category group: gida 15–250 TL, icecek 10–120 TL, temizlik 30–400 TL, kisisel_bakim 25–350 TL (as of 2026-01-01) |
| Inflation | ~2.5% per month on average, applied as **step increases every 3–6 weeks** per product (step size so that the long-run average matches). Prices are sticky between steps. |
| Store level | A ×1.00, B ×0.95, C ×1.05, plus a fixed per-product/store factor in ±5% |
| Campaigns | At any time ~10% of a store's products are on campaign; duration 7–14 days; discount 10–30%. Campaign price < normal price. |
| Stock | ~95% in stock; occasional out-of-stock spells of 2–5 days |
| Assortment | Each store sells a seeded random 60–80% subset of products; the subsets differ between stores. Fixed over the horizon. |
| Rounding | Prices end in .90 / .95 / .99 / .50 / .00 (realistic shelf prices) |

Currency is always TRY, VAT included.

## 4. Store formats

### Store A — "MegaMarket" (REST API)
- FastAPI service in Docker, port from config (default `8001`).
- `GET /v1/products?date=YYYY-MM-DD&page=1&size=100`
  - `date` optional; defaults to the simulated clock date. Dates before 2026-06-01 → 404; after the clock → 404.
  - `size` max 100.
  - Auth: header `X-API-Key` must equal `STORE_A_API_KEY` from `.env`; otherwise 401.
- Response:
```json
{
  "date": "2026-09-03",
  "page": 1,
  "size": 100,
  "total_items": 734,
  "total_pages": 8,
  "items": [
    {
      "id": "MM-000123",
      "barcode": "8690000000001",
      "name": "Coca-Cola 1 L",
      "brand": "Coca-Cola",
      "category": "Içecek",
      "price_kurus": 4590,
      "campaign_price_kurus": null,
      "in_stock": true,
      "updated_at": "2026-09-03T06:12:44Z"
    }
  ]
}
```
- Names are clean. Timestamps UTC.
- Transport chaos: ~2% of requests return 500; more than 60 requests per minute per API key → 429 with `Retry-After` header.
- `GET /health` without auth.

### Store B — "UcuzAl" (daily CSV drop)
- Files written to `data/drop/ucuzal/ucuzal_fiyat_YYYYMMDD.csv` (local folder, simulates an SFTP drop).
- One file per day containing that day's snapshot. File mtime = delivery time (normally day+1 02:00 Europe/Istanbul).
- Format: UTF-8, separator `;`, decimal comma (`"45,90"`), Turkish headers:
  `urun_kodu;urun_adi;marka;kategori;fiyat;kampanyali_fiyat;stok_adedi;tarih`
  - `urun_kodu`: own SKU like `UA-48213`; **no barcode**
  - `urun_adi`: free text with variations (see §5)
  - `kampanyali_fiyat`: empty if no campaign
  - `stok_adedi`: integer stock count, `0` = out of stock
  - `tarih`: the snapshot day, `YYYY-MM-DD`, no time

### Store C — "Kasa" (Postgres OLTP)
- Postgres in Docker, database `kasa`, port from config (default `5433`).
- Tables:
  - `products(product_id SERIAL PK, barcode VARCHAR(13) NULL, name TEXT, brand TEXT, category TEXT, created_at TIMESTAMP)`
  - `prices(id BIGSERIAL PK, product_id INT FK, price NUMERIC(10,2), campaign_price NUMERIC(10,2) NULL, stock_status VARCHAR(3) CHECK IN ('VAR','YOK'), updated_at TIMESTAMP)` — **timestamp without time zone**, values are Europe/Istanbul local time
- `prices` gets a new row **only when** price, campaign_price or stock_status changes (change log, not daily snapshot). `updated_at` has a seeded time of day.
- ~5% of products have NULL barcode.
- Names are UPPERCASE with Turkish casing rules (i → İ, ı → I).
- `products` holds **current state only**: when a barcode changes, the row is UPDATED in place (old value lost).
- A read-only role `readonly_user` (password from `.env`) with SELECT only. Writes are done by an admin role used only by the simulator.

## 5. Chaos calendar (public part)

All chaos is seeded and logged to `_truth/chaos_log.parquet`.

| Event | Store | When | Details |
|---|---|---|---|
| Schema change: new column `indirim_orani` | B | from 2026-08-30 onward | Inserted before `tarih`; value = discount % as decimal-comma string or empty |
| Missing day | B | 2026-07-15 | File never delivered |
| Late file | B | 2026-10-10 | File for 10 Oct delivered with 11 Oct batch (mtime = 2026-10-12 02:00) |
| Bad prices | A, B, C | ~0.3% of rows | Types: zero, negative, ×100, ÷100. Only in store output; world_prices stays correct |
| Barcode overwrite | C | 2026-09-28 | 5 products get a new barcode, UPDATE in place |
| Name variations | B (always), C (uppercase) | continuous | B per-SKU variant of the canonical name: case changes, unit spelling (`1L` / `1 LT` / `1lt` / `1000 ml`), word reorder, missing Turkish chars (ş→s, ğ→g), occasional small typo. ~10% of B SKUs change name once in the period |
| API errors and rate limit | A | continuous | see §4 |

### 5.1 Hidden events
- File `simulator/config/hidden_events.yaml` (provided separately) defines additional events on **future dates (after 2026-11-27)**. The simulator must load and apply them during `next-day` and log them to `chaos_log`.
- **Never print, summarize, quote or describe the contents of `hidden_events.yaml`** in chat output, logs, README, docs, commit messages or test names. Tests may verify that hidden events are applied, but only via a generic check (e.g. "every event in the file appears in chaos_log") without naming them.
- If the file is missing, run without hidden events (no error).

## 6. Commands and project layout

Python 3.11+, dependency management with `uv`. Config via `.env` (commit `.env.example`, not `.env`). **No hardcoded hosts, ports, paths or credentials** in code; read everything from config/env.

```
make up          # docker compose up -d (store-a API + store-c Postgres)
make down
make fetch-products   # (re)build simulator/seed/products.parquet (normally not needed)
make backfill    # generate 2026-06-01 → 2026-11-27 for A, B, C + _truth; idempotent (re-run = same result, no duplicates)
make next-day    # advance clock by one day
make reset       # wipe generated data + DB, clock back to start
make verify      # reproducibility check (see §7)
make samples     # write evidence files (see §7)
make test
```

Suggested layout (adjust in the plan if needed):
```
fiyatradar/
├── docker-compose.yml
├── Makefile
├── .env.example
├── pyproject.toml
├── README.md
├── data/drop/ucuzal/            # B output (gitignored)
├── docs/evidence/T0/            # outputs of `make samples` (committed)
└── simulator/
    ├── config/
    │   ├── settings.py
    │   └── hidden_events.yaml   # provided separately, do not describe
    ├── seed/products.parquet
    ├── scripts/fetch_products.py
    ├── world/                   # world model: prices, campaigns, stock, chaos calendar
    ├── stores/
    │   ├── store_a_api/         # FastAPI app + Dockerfile
    │   ├── store_b_csv/
    │   └── store_c_postgres/    # schema.sql, loader
    ├── state/clock.json
    ├── _truth/
    └── tests/
```

## 7. Acceptance checks (must be automated where possible)

1. `make up && make backfill` works on a fresh Mac with Docker + uv, following README in ≤ 5 steps.
2. A: paginated JSON as specified; `price_kurus` int; null campaign when none; EAN-13; UTC; 401 without key; 429 above 60 req/min; occasional 500.
3. B: one CSV per delivered day; `;` separator; decimal comma; Turkish headers; SKU + free-text name; no barcode; `tarih` column; `indirim_orani` from 2026-08-30.
4. C: `readonly_user` can SELECT but not INSERT; `prices` is a change log; naive local timestamps; some NULL barcodes.
5. ~1,000 products (or documented count); each store covers 60–80%; store sets differ.
6. ≥180 days of history; `make next-day` adds a day without changing earlier days.
7. `make verify`: runs backfill twice into two temp locations with the same seed and compares content hashes of B files, A responses for a sample of dates, and C table dumps → must be identical. Also checks that a different seed gives different data.
8. Every public chaos type from §5 appears at least once in `chaos_log`, and each logged event is actually present in the store output (test).
9. `make samples` writes to `docs/evidence/T0/`: one A page JSON, first 20 lines of a B CSV (before and after 2026-08-30), a C query result (products + prices for 3 products), one example per public chaos type (from chaos_log + the corresponding store output), and the `make verify` output.

## 8. README
- What the simulator is and why (one paragraph), architecture diagram (ASCII is fine), quickstart, store format reference, commands, and a clear note: "`simulator/_truth/` is ground truth; pipeline code must never read it."
- Do not mention hidden events beyond: "Additional undisclosed events may occur on future simulated days."
