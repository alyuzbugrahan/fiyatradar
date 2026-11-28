# Public chaos examples

One example per public chaos type: the `chaos_log` row and what the store output shows.

## schema_change (B)

**chaos_log**

```json
{
  "event_id": "schema_change:B:2026-08-30",
  "store": "B",
  "date": "2026-08-30",
  "type": "schema_change",
  "store_product_id": null,
  "details": {
    "added_column": "indirim_orani"
  }
}
```

**store output**

```
ucuzal_fiyat_20260829.csv: urun_kodu;urun_adi;marka;kategori;fiyat;kampanyali_fiyat;stok_adedi;tarih
ucuzal_fiyat_20260830.csv: urun_kodu;urun_adi;marka;kategori;fiyat;kampanyali_fiyat;stok_adedi;indirim_orani;tarih
```

## missing_file (B)

**chaos_log**

```json
{
  "event_id": "missing_file:B:2026-07-15",
  "store": "B",
  "date": "2026-07-15",
  "type": "missing_file",
  "store_product_id": null,
  "details": {}
}
```

**store output**

```
ucuzal_fiyat_20260714.csv: present
ucuzal_fiyat_20260715.csv: MISSING
ucuzal_fiyat_20260716.csv: present
```

## late_file (B)

**chaos_log**

```json
{
  "event_id": "late_file:B:2026-10-10",
  "store": "B",
  "date": "2026-10-10",
  "type": "late_file",
  "store_product_id": null,
  "details": {
    "delivered_at": "2026-10-12 02:00:00+03:00",
    "delivered_with": "2026-10-11"
  }
}
```

**store output**

```
ucuzal_fiyat_20261009.csv  mtime 2026-10-10 02:00 +0300
ucuzal_fiyat_20261010.csv  mtime 2026-10-12 02:00 +0300
ucuzal_fiyat_20261011.csv  mtime 2026-10-12 02:00 +0300
ucuzal_fiyat_20261012.csv  mtime 2026-10-13 02:00 +0300
```

## bad_price (A)

**chaos_log**

```json
{
  "event_id": "bad_price:A:2026-06-02:MM-088992",
  "store": "A",
  "date": "2026-06-02",
  "type": "bad_price",
  "store_product_id": "MM-088992",
  "details": {
    "corrupted_kurus": 259,
    "kind": "div100",
    "original_kurus": 25990
  }
}
```

**store output**

```json
{
  "id": "MM-088992",
  "barcode": "8692424801756",
  "name": "Eriş Çok Amaçlı Buğday Unu 2 KG",
  "brand": "Eriş",
  "category": "Gıda",
  "price_kurus": 259,
  "campaign_price_kurus": null,
  "in_stock": true,
  "updated_at": "2026-06-02T05:43:58Z"
}
```

## bad_price (B)

**chaos_log**

```json
{
  "event_id": "bad_price:B:2026-06-01:UA-12890",
  "store": "B",
  "date": "2026-06-01",
  "type": "bad_price",
  "store_product_id": "UA-12890",
  "details": {
    "corrupted_kurus": 0,
    "kind": "zero",
    "original_kurus": 5499
  }
}
```

**store output**

```
urun_kodu;urun_adi;marka;kategori;fiyat;kampanyali_fiyat;stok_adedi;tarih
UA-12890;Namet Dana Kaburga Füme Et 130 Gr;Namet;Gıda;0,00;;3;2026-06-01
```

## bad_price (C)

**chaos_log**

```json
{
  "event_id": "bad_price:C:2026-06-01:212",
  "store": "C",
  "date": "2026-06-01",
  "type": "bad_price",
  "store_product_id": "212",
  "details": {
    "corrupted_kurus": -4199,
    "kind": "negative",
    "original_kurus": 4199
  }
}
```

**store output**

```
-- SELECT * FROM prices WHERE product_id = %s AND updated_at::date BETWEEN %s AND %s ORDER BY id
 id product_id  price campaign_price stock_status          updated_at
 23        212 -41.99           NULL          VAR 2026-06-01 06:46:01
695        212  41.99           NULL          VAR 2026-06-02 11:17:55
```

## barcode_overwrite (C)

**chaos_log**

```json
{
  "event_id": "barcode_overwrite:C:2026-09-28:192",
  "store": "C",
  "date": "2026-09-28",
  "type": "barcode_overwrite",
  "store_product_id": "192",
  "details": {
    "new_barcode": "8694885697473",
    "old_barcode": "8682530221814"
  }
}
```

**store output**

```
-- SELECT product_id, barcode, name FROM products WHERE product_id = %s
product_id       barcode   name
       192 8694885697473 GEVREK
```

## name_variation (B)

**chaos_log**

```json
{
  "event_id": "name_variation:B:UA-00127",
  "store": "B",
  "date": "2026-06-01",
  "type": "name_variation",
  "store_product_id": "UA-00127",
  "details": {
    "canonical": "Dimes milkshake 310 çilekli 310 ml",
    "variant": "MILKSHAKE 310 CILEKLI 0,31LT DIMES"
  }
}
```

**store output**

```
urun_kodu;urun_adi;marka;kategori;fiyat;kampanyali_fiyat;stok_adedi;tarih
UA-00127;MILKSHAKE 310 CILEKLI 0,31LT DIMES;Dimes;İçecek;91,50;;93;2026-06-01
```

## name_variation (C)

**chaos_log**

```json
{
  "event_id": "name_variation:C",
  "store": "C",
  "date": "2026-06-01",
  "type": "name_variation",
  "store_product_id": null,
  "details": {
    "rule": "uppercase"
  }
}
```

**store output**

```
-- SELECT product_id, name, brand FROM products ORDER BY product_id LIMIT 3
product_id                                                                       name    brand
         1 NIVEA SUN HASSAS ANINDA KORUMA GÜNEŞ ALERJİSİNE KARŞI SPREY SPF 50+ 200 ML    Nivea
         2                                                          COLBY JACK CHEESE Kirkland
         3            REVLON COLORSİLK BEAUTİFUL COLOR SAÇ BOYASI 55 AÇIK KIZIL KAHVE   Revlon
```

## name_change (B)

**chaos_log**

```json
{
  "event_id": "name_change:B:UA-62764",
  "store": "B",
  "date": "2026-06-15",
  "type": "name_change",
  "store_product_id": "UA-62764",
  "details": {
    "new_name": "Ariel Laundry Pods",
    "old_name": "ariel laundry pods"
  }
}
```

**store output**

```
ucuzal_fiyat_20260614.csv
urun_kodu;urun_adi;marka;kategori;fiyat;kampanyali_fiyat;stok_adedi;tarih
UA-62764;ariel laundry pods;Ariel;Temizlik;98,90;80,00;154;2026-06-14

ucuzal_fiyat_20260615.csv
urun_kodu;urun_adi;marka;kategori;fiyat;kampanyali_fiyat;stok_adedi;tarih
UA-62764;Ariel Laundry Pods;Ariel;Temizlik;98,90;80,00;87;2026-06-15
```

## api_error (A)

**chaos_log**

```json
{
  "event_id": "api_error:A",
  "store": "A",
  "date": "2026-06-01",
  "type": "api_error",
  "store_product_id": null,
  "details": {
    "scope": "continuous, every request"
  }
}
```

**store output**

```
forced error rate 1.0 -> HTTP 500 {"detail":"Internal server error"}
configured error rate: 0.02
```

## rate_limit (A)

**chaos_log**

```json
{
  "event_id": "rate_limit:A",
  "store": "A",
  "date": "2026-06-01",
  "type": "rate_limit",
  "store_product_id": null,
  "details": {
    "scope": "continuous, every request"
  }
}
```

**store output**

```
60 requests -> HTTP 200; request 61 -> HTTP 429, Retry-After: 60
```
