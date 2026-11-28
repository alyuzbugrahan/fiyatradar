# FiyatRadar

FiyatRadar is a (fictional) Turkish price-comparison platform. Partner stores deliver their prices in very
different ways, so before any data pipeline can be built it needs something realistic to ingest. This
repository currently contains that something: the **store source-system simulator** (T0), a local,
fully reproducible stand-in for three external store systems: a REST API, a daily CSV drop and a Postgres
OLTP database. All three are rendered from one ground-truth world model, with realistic data problems
injected on a seeded calendar. The pipeline (later tasks) treats the simulator as a black box.

> **`simulator/_truth/` is ground truth; pipeline code must never read it.** Only tests and evaluation
> code may use it.

Spec: [`docs/specs/SPEC_T0_simulator.md`](docs/specs/SPEC_T0_simulator.md) ·
Evidence: [`docs/evidence/T0/`](docs/evidence/T0/)

## Architecture

```
              simulator/seed/products.parquet (1,000 real products, committed)
                                   │
  ┌────────────────────────────────▼─────────────────────────────────┐
  │ World model (simulator/world)                                    │
  │  price / campaign / stock path per (product, store) over         │
  │  2026-2027, from an RNG keyed by (SEED, product, store)          │
  │  + seeded chaos calendar                                         │──► simulator/_truth/*.parquet
  └───────┬──────────────────────┬──────────────────────┬────────────┘    (ground truth + chaos_log)
          │ render + chaos       │                      │
          ▼                      ▼                      ▼
  Store A "MegaMarket"    Store B "UcuzAl"       Store C "Kasa"
  JSON snapshots          daily CSV drop         Postgres (Docker)
  → FastAPI (Docker)      data/drop/ucuzal/      products + prices change log

  simulator/state/clock.json = simulated "today" (read by all stores)
```

`make next-day` advances the simulated clock by one day and makes that day available in all three stores.
History only grows: earlier days never change.

## Quickstart

Requirements: macOS/Linux with Docker and [uv](https://docs.astral.sh/uv/) (Python 3.11+ is installed by uv).

```bash
cp .env.example .env        # 1. configuration (ports, credentials, seed)
make up                     # 2. start the Store A API and the Store C Postgres
make backfill               # 3. generate 2026-06-01 .. 2026-11-27 for all stores (~5 s)
make verify                 # 4. optional: reproducibility check
curl -H "X-API-Key: change-me-megamarket-key" "http://127.0.0.1:8001/v1/products?size=2"   # 5. try it
```

## Commands

| Command | What it does |
|---|---|
| `make up` / `make down` | Start / stop the Store A API and the Store C Postgres (`docker compose`) |
| `make backfill` | Regenerate 2026-06-01 → 2026-11-27 for A, B, C and ground truth. Idempotent: re-running gives identical output |
| `make next-day` | Advance the clock by one day and publish that day in all stores |
| `make reset` | Delete generated data, recreate the Store C tables, put the clock before the first day |
| `make verify` | Backfill three isolated runs (same seed twice, a different seed once) and compare content hashes of A responses, B files, C tables and ground truth |
| `make samples` | Write evidence files to `docs/evidence/T0/` (needs a completed backfill) |
| `make test` | Run the test suite (Store C tests need `make up`; they skip otherwise) |
| `make fetch-products` | Rebuild the product seed from Open Food Facts (normally not needed) |

All hosts, ports, paths, credentials and the seed come from `.env` (see `.env.example`).

## Store formats

### Store A: MegaMarket (REST API)

`GET /v1/products?date=YYYY-MM-DD&page=1&size=100`, header `X-API-Key: <STORE_A_API_KEY>`.

- `date` defaults to the simulated clock date. Dates before 2026-06-01 or after the clock return 404.
- `size` ≤ 100. Missing or wrong key → 401. More than 60 requests/minute per key → 429 with `Retry-After`.
  About 2% of requests fail with 500. `GET /health` needs no key.
- Items: `id` (`MM-000123`), `barcode` (EAN-13), clean `name`, `brand`, `category`, `price_kurus` (int),
  `campaign_price_kurus` (int or `null`), `in_stock` (bool), `updated_at` (UTC, `...Z`).

Example: [`docs/evidence/T0/store_a_page.json`](docs/evidence/T0/store_a_page.json)

### Store B: UcuzAl (daily CSV drop)

`data/drop/ucuzal/ucuzal_fiyat_YYYYMMDD.csv`, one snapshot per day. The file mtime is the delivery time
(normally the next day 02:00 Europe/Istanbul).

- UTF-8, `;` separator, decimal comma (`45,90`), Turkish headers:
  `urun_kodu;urun_adi;marka;kategori;fiyat;kampanyali_fiyat;stok_adedi;tarih`
- `urun_kodu` is the store's own SKU (`UA-48213`); there is **no barcode**. `urun_adi` is free text with
  per-SKU variations. `kampanyali_fiyat` is empty without a campaign. `stok_adedi` is a count (`0` = out of
  stock). `tarih` is the snapshot day.
- From 2026-08-30 an `indirim_orani` column (discount %, decimal comma, or empty) appears before `tarih`.

Examples: [`store_b_head_20260829.csv`](docs/evidence/T0/store_b_head_20260829.csv),
[`store_b_head_20260830.csv`](docs/evidence/T0/store_b_head_20260830.csv)

### Store C: Kasa (Postgres OLTP)

Database `kasa` on port 5433. Connect read-only as `readonly_user` (SELECT only).

- `products(product_id, barcode NULL, name, brand, category, created_at)`: current state only; updates
  overwrite in place. Names are upper case with Turkish casing rules. ~5% of barcodes are NULL.
- `prices(id, product_id, price, campaign_price NULL, stock_status 'VAR'|'YOK', updated_at)`: a change
  log. A row is written only when price, campaign price or stock status changes. `updated_at` is
  `timestamp without time zone` holding Europe/Istanbul local time.

Example: [`docs/evidence/T0/store_c_query.txt`](docs/evidence/T0/store_c_query.txt)

## World model and chaos

- **Determinism:** one `SEED` (default 42). Every value is drawn from an RNG keyed by a stable hash of
  (seed, purpose, entity, store), and price paths are planned over the fixed horizon 2026-01-01 → 2027-12-31.
  Generating a day alone or within any range gives the same result. Transport errors in Store A are
  intentionally random.
- **Prices:** base price per category group, ~2.5%/month inflation applied as step increases every 3–6 weeks,
  store levels A ×1.00 / B ×0.95 / C ×1.05 plus a ±5% per-product factor, ~10% of products on a 7–14 day
  campaign with 10–30% discount, ~95% in stock, shelf endings .90/.95/.99/.50/.00. Each store sells a fixed
  60–80% subset of the catalog.
- **Public chaos** (all logged to `_truth/chaos_log.parquet`): B schema change (2026-08-30), B missing file
  (2026-07-15), B late file (2026-10-10, delivered with the next batch), ~0.3% bad prices in A, B and C
  (zero, negative, ×100, ÷100; ground truth stays correct), C barcode overwrite for 5 products (2026-09-28),
  B name variations and one-off renames for ~10% of SKUs, C upper-case names, A API errors and rate limiting.
  One example of each: [`docs/evidence/T0/chaos_examples.md`](docs/evidence/T0/chaos_examples.md).
- Additional undisclosed events may occur on future simulated days.

## Product catalog

`simulator/seed/products.parquet` (committed) holds 1,000 real products built by
`simulator/scripts/fetch_products.py`.

| Group | Source |
|---|---|
| `gida`, `icecek` | Open Food Facts, products sold in Turkey, via the search-a-licious API |
| `kisisel_bakim` | Open Beauty Facts, products sold in Turkey |
| `temizlik` | Open Products Facts, searched by brand (international and Turkish brands on Turkish shelves), no country filter |

Deviations from the spec and their reasons:
- Food uses OFF's search-a-licious API instead of `cgi/search.pl`, which returns HTTP 503 on deep pages.
- Open data has almost no cleaning products tagged as sold in Turkey, so `temizlik` is filled by brand
  without a country filter. Most of these names are French or German. Turkish cleaning brands are in the
  brand list but are barely present in open data.

Catalog rules: valid EAN-13 barcodes only; supplements are excluded; at most 12 products per brand per
group; brand spellings are unified by a Turkish-aware, accent-insensitive key, and cleaning product names
always contain the brand.

### Known issues
- `Baby Me Leke Çıkarıcı` (a stain remover) is classified as `kisisel_bakim`, because every Open Beauty
  Facts product is mapped to personal care.
- Brands that only appear in ASCII upper case are title-cased with Turkish rules, so an `I` becomes `ı`
  even in non-Turkish names (e.g. `Rollıng Pops`, `Patıswıss`).
- Open Food Facts categories are user-entered, so a few products sit in an unexpected group.

## Repository layout

```
docker-compose.yml  Makefile  .env.example  pyproject.toml
simulator/
  config/        settings (env-driven) and scheduled event configuration
  seed/          products.parquet (committed)
  scripts/       fetch_products.py
  world/         rng, catalog, prices, chaos calendar, clock, ground-truth writer
  stores/        store_a_api (FastAPI + Dockerfile), store_b_csv, store_c_postgres (schema + loader)
  engine.py      backfill / next-day / reset      cli.py, verify.py, samples.py
  tests/
  _truth/        ground truth (generated, git-ignored except README)
data/            generated store output (git-ignored)
docs/            specs/, evidence/T0/
```
