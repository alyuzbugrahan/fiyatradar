# Ground truth

Ground truth. Only tests and evaluation code may read this folder. Pipeline code must never read it.

| File | Content |
|---|---|
| `products_master.parquet` | canonical products (master_id, barcode, name, brand, category_group) |
| `store_product_map.parquet` | (store, store_product_id, master_id, valid_from, valid_to) |
| `world_prices.parquet` | true daily price, campaign price, stock per (master_id, store, date) |
| `chaos_log.parquet` | every injected problem: event_id, store, date, type, store_product_id, details (JSON) |
