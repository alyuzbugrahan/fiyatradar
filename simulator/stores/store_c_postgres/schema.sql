-- Store C "Kasa" OLTP schema. Recreated by the simulator on backfill/reset.
DROP TABLE IF EXISTS prices;
DROP TABLE IF EXISTS products;

-- Current state only: updates overwrite values in place.
CREATE TABLE products (
    product_id  SERIAL PRIMARY KEY,
    barcode     VARCHAR(13) NULL,
    name        TEXT NOT NULL,
    brand       TEXT,
    category    TEXT,
    created_at  TIMESTAMP NOT NULL
);

-- Change log: a row is written only when price, campaign_price or stock_status changes.
-- updated_at is Europe/Istanbul local time without time zone.
CREATE TABLE prices (
    id              BIGSERIAL PRIMARY KEY,
    product_id      INT NOT NULL REFERENCES products (product_id),
    price           NUMERIC(10, 2) NOT NULL,
    campaign_price  NUMERIC(10, 2) NULL,
    stock_status    VARCHAR(3) NOT NULL CHECK (stock_status IN ('VAR', 'YOK')),
    updated_at      TIMESTAMP NOT NULL
);

CREATE INDEX prices_product_id_updated_at ON prices (product_id, updated_at);
