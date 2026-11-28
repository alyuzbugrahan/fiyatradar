"""Store A and B formats and the public chaos that shows up in them (no database needed)."""

import csv
import io
import re
from datetime import date, timedelta

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from simulator.config.settings import BACKFILL_START
from simulator.engine import Simulator
from simulator.scripts.fetch_products import is_valid_ean13
from simulator.stores.common import store_day
from simulator.stores.store_a_api.app import create_app
from simulator.stores.store_a_api.snapshot import write_snapshot
from simulator.stores.store_b_csv.writer import BASE_COLUMNS, decimal_comma, file_name, render_csv, write_batch
from simulator.world.chaos.public import BAD_PRICE_KINDS, b_delivery_time
from simulator.world.clock import write_clock

DAYS = [BACKFILL_START, date(2026, 8, 29), date(2026, 8, 30), date(2026, 9, 3)]


@pytest.fixture(scope="module")
def sim(tmp_path_factory):
    from simulator.config.settings import load_settings

    s = load_settings().with_(output_root=tmp_path_factory.mktemp("stores"))
    sim = Simulator(s)
    for d in DAYS:
        write_snapshot(s.store_a_dir, sim.world, sim.chaos, sim.scheduled, d)
    write_clock(s.clock_path, date(2026, 9, 3))
    return sim


def client(sim, error_rate=0.0, rate_limit=10**6):
    s = sim.s
    return TestClient(create_app(s.store_a_dir, s.clock_path, s.store_a_api_key, error_rate, rate_limit))


def get(c, sim, **params):
    return c.get("/v1/products", params=params, headers={"X-API-Key": sim.s.store_a_api_key})


# --- Store A -------------------------------------------------------------------------------------

def test_a_page_format(sim):
    body = get(client(sim), sim, date="2026-09-03", page=2, size=100).json()
    assert {k: body[k] for k in ("date", "page", "size")} == {"date": "2026-09-03", "page": 2, "size": 100}
    assert body["total_pages"] == -(-body["total_items"] // 100) and len(body["items"]) == 100
    for it in body["items"]:
        assert set(it) == {"id", "barcode", "name", "brand", "category", "price_kurus", "campaign_price_kurus",
                           "in_stock", "updated_at"}
        assert isinstance(it["price_kurus"], int) and isinstance(it["in_stock"], bool)
        assert it["campaign_price_kurus"] is None or isinstance(it["campaign_price_kurus"], int)
        assert is_valid_ean13(it["barcode"]) and re.fullmatch(r"MM-\d{6}", it["id"])
        assert re.fullmatch(r"2026-09-03T\d\d:\d\d:\d\dZ", it["updated_at"])
    assert any(it["campaign_price_kurus"] is None for it in body["items"])


def test_a_defaults_to_clock_date_and_pages_cover_all(sim):
    c = client(sim)
    first = get(c, sim).json()
    assert first["date"] == "2026-09-03"
    ids = [it["id"] for p in range(1, first["total_pages"] + 1) for it in get(c, sim, page=p).json()["items"]]
    assert len(ids) == len(set(ids)) == first["total_items"]


def test_a_auth_dates_and_size(sim):
    c = client(sim)
    assert c.get("/v1/products").status_code == 401
    assert c.get("/v1/products", headers={"X-API-Key": "wrong"}).status_code == 401
    assert c.get("/health").json() == {"status": "ok"}
    assert get(c, sim, date="2026-05-31").status_code == 404
    after = get(c, sim, date="2026-09-04")
    assert after.status_code == 404 and "not available yet" in after.json()["detail"]
    assert get(c, sim, size=101).status_code == 422


def test_a_rate_limit_and_errors(sim):
    c = client(sim, rate_limit=60)
    codes = [get(c, sim, size=1).status_code for _ in range(61)]
    assert codes[:60] == [200] * 60 and codes[60] == 429
    assert int(get(c, sim, size=1).headers["Retry-After"]) >= 1
    assert get(client(sim, error_rate=1.0), sim).status_code == 500


# --- Store B -------------------------------------------------------------------------------------

def b_rows(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text), delimiter=";"))


def test_b_format_before_and_after_schema_change(sim):
    before = render_csv(sim.world, sim.chaos, date(2026, 8, 29))
    after = render_csv(sim.world, sim.chaos, date(2026, 8, 30))
    assert before.splitlines()[0].split(";") == BASE_COLUMNS + ["tarih"]
    assert after.splitlines()[0].split(";") == BASE_COLUMNS + ["indirim_orani", "tarih"]
    rows = b_rows(after)
    assert all(re.fullmatch(r"UA-\d{5}", r["urun_kodu"]) for r in rows)
    assert all(re.fullmatch(r"-?\d+,\d\d", r["fiyat"]) for r in rows)
    assert all(r["tarih"] == "2026-08-30" for r in rows)
    assert all(r["stok_adedi"].isdigit() for r in rows) and any(r["stok_adedi"] == "0" for r in rows)
    with_camp = [r for r in rows if r["kampanyali_fiyat"]]
    assert with_camp and all(re.fullmatch(r"\d+,\d\d", r["indirim_orani"]) for r in with_camp)
    assert all(r["indirim_orani"] == "" for r in rows if not r["kampanyali_fiyat"])
    assert "barcode" not in after and "barkod" not in after


def test_b_delivery_missing_and_late(sim, tmp_path):
    out = tmp_path / "drop"
    for d in (date(2026, 7, 14), date(2026, 7, 15), date(2026, 10, 10), date(2026, 10, 11)):
        write_batch(out, sim.world, sim.chaos, sim.scheduled, d)
    names = sorted(p.name for p in out.iterdir())
    assert names == [file_name(date(2026, 7, 14)), file_name(date(2026, 10, 10)), file_name(date(2026, 10, 11))]
    assert (out / file_name(date(2026, 7, 14))).stat().st_mtime == b_delivery_time(date(2026, 7, 14)).timestamp()
    late = (out / file_name(date(2026, 10, 10))).stat().st_mtime
    assert late == pd.Timestamp("2026-10-12 02:00", tz="Europe/Istanbul").timestamp()


# --- Public chaos is visible in the outputs ------------------------------------------------------

def test_every_public_chaos_type_is_logged(sim):
    from simulator.config.settings import BACKFILL_END

    types = {e.type for e in sim.chaos.events(BACKFILL_START, BACKFILL_END)}
    assert types == {"schema_change", "missing_file", "late_file", "bad_price", "barcode_overwrite",
                     "name_variation", "name_change", "api_error", "rate_limit"}


def test_bad_prices_appear_in_store_outputs(sim):
    end = BACKFILL_START + timedelta(days=60)
    events = sim.chaos.bad_price_events("A", BACKFILL_START, end) + sim.chaos.bad_price_events("B", BACKFILL_START, end)
    assert {e.details["kind"] for e in events} == set(BAD_PRICE_KINDS)
    for e in events[:20]:
        day = store_day(sim.world, sim.chaos, e.store, e.date).set_index("store_product_id")
        assert day.loc[e.store_product_id, "price_kurus"] == e.details["corrupted_kurus"]
        assert day.loc[e.store_product_id, "true_price_kurus"] == e.details["original_kurus"]
        if e.store == "B":
            row = next(r for r in b_rows(render_csv(sim.world, sim.chaos, e.date)) if r["urun_kodu"] == e.store_product_id)
            assert row["fiyat"] == decimal_comma(e.details["corrupted_kurus"])
    # Ground truth stays correct.
    e = events[0]
    truth = sim.world.day(e.store, e.date)
    assert e.details["original_kurus"] in truth["price_kurus"].to_numpy()


def test_b_names_vary_and_change_once(sim):
    names = sim.chaos.b_names()
    assert (names["name0"] != names["canonical"]).mean() > 0.5
    assert 0.05 <= names["rename_day"].notna().mean() <= 0.15
    row = names[names["rename_day"].notna()].iloc[0]
    by_day = lambda d: {r["urun_kodu"]: r["urun_adi"] for r in b_rows(render_csv(sim.world, sim.chaos, d))}
    assert by_day(row.rename_day - timedelta(days=1))[row.store_product_id] == row.name0
    assert by_day(row.rename_day)[row.store_product_id] == row.name1 != row.name0
