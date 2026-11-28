# FiyatRadar

FiyatRadar is a (fictional) Turkish price-comparison platform. This repository currently contains the
**store source-system simulator** (T0): a local, reproducible stand-in for three partner store systems.
See `docs/specs/SPEC_T0_simulator.md`.

## Product catalog

`simulator/seed/products.parquet` (committed) holds ~1,000 real products built by
`simulator/scripts/fetch_products.py` (`make fetch-products`; normally not needed).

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
