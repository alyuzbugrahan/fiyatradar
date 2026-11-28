"""Writes evidence files for the T0 acceptance checks to `docs/evidence/T0/`.

Evidence covers the backfill window and the public chaos types only, and is read from the generated
store outputs (plus ground truth for the chaos log).
"""

from __future__ import annotations

import contextlib
import io
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from fastapi.testclient import TestClient

from simulator.config.settings import BACKFILL_END, BACKFILL_START, LOCAL_TZ, REPO_ROOT, Settings
from simulator.stores.store_a_api.app import create_app
from simulator.stores.store_b_csv.writer import file_name as b_file_name
from simulator.stores.store_c_postgres import loader
from simulator.world.clock import read_clock

EVIDENCE_DIR = REPO_ROOT / "docs" / "evidence" / "T0"
PUBLIC_TYPES = ("schema_change", "missing_file", "late_file", "bad_price", "barcode_overwrite",
                "name_variation", "name_change", "api_error", "rate_limit")
A_SAMPLE_DATE = date(2026, 9, 3)
B_SAMPLE_DATES = (date(2026, 8, 29), date(2026, 8, 30))


class Evidence:
    def __init__(self, s: Settings):
        self.s = s
        self.api = TestClient(create_app(s.store_a_dir, s.clock_path, s.store_a_api_key, 0.0, 10**9))
        log = pd.read_parquet(s.truth_dir / "chaos_log.parquet")
        self.log = log[log["type"].isin(PUBLIC_TYPES) & (log["date"] <= BACKFILL_END)].reset_index(drop=True)

    # -- store outputs --------------------------------------------------------------------------------
    def a_get(self, **params) -> dict:
        return self.api.get("/v1/products", params=params, headers={"X-API-Key": self.s.store_a_api_key}).json()

    def a_item(self, d: date, product_id: str) -> dict:
        page, total = 1, 1
        while page <= total:
            body = self.a_get(date=str(d), page=page)
            for it in body["items"]:
                if it["id"] == product_id:
                    return it
            total, page = body["total_pages"], page + 1
        raise KeyError(product_id)

    def b_path(self, d: date) -> Path:
        return self.s.store_b_dir / b_file_name(d)

    def b_lines(self, d: date, sku: str | None = None) -> str:
        lines = self.b_path(d).read_text(encoding="utf-8").splitlines()
        return "\n".join([lines[0]] + [ln for ln in lines[1:] if sku is None or ln.startswith(sku + ";")])

    def c_query(self, query: str, *args) -> str:
        with loader.connect(self.s, readonly=True) as conn:
            cur = conn.execute(query, args)
            df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
        return f"-- {query}\n" + df.astype(object).where(df.notna(), "NULL").to_string(index=False)

    # -- chaos log ------------------------------------------------------------------------------------
    def event(self, type_: str, store: str | None = None, ok=lambda e: True) -> pd.Series:
        rows = self.log[(self.log["type"] == type_) & ((self.log["store"] == store) if store else True)]
        return next(e for _, e in rows.iterrows() if ok(e))

    @staticmethod
    def event_json(e: pd.Series) -> str:
        d = {k: (str(v) if isinstance(v, date) else None if pd.isna(v) else v) for k, v in e.to_dict().items()}
        d["details"] = json.loads(d["details"])
        return json.dumps(d, ensure_ascii=False, indent=2)

    def chaos_examples(self) -> str:
        parts = ["# Public chaos examples\n",
                 "One example per public chaos type: the `chaos_log` row and what the store output shows.\n"]

        def section(title: str, e: pd.Series, output: str, lang: str = "") -> None:
            parts.append(f"## {title}\n\n**chaos_log**\n\n```json\n{self.event_json(e)}\n```\n\n"
                         f"**store output**\n\n```{lang}\n{output}\n```\n")

        e = self.event("schema_change", "B")
        section("schema_change (B)", e, "\n".join(
            f"{b_file_name(d)}: {self.b_path(d).read_text(encoding='utf-8').splitlines()[0]}" for d in B_SAMPLE_DATES))

        e = self.event("missing_file", "B")
        around = [e["date"] + timedelta(days=k) for k in (-1, 0, 1)]
        section("missing_file (B)", e, "\n".join(
            f"{b_file_name(d)}: {'present' if self.b_path(d).exists() else 'MISSING'}" for d in around))

        e = self.event("late_file", "B")
        around = [e["date"] + timedelta(days=k) for k in (-1, 0, 1, 2)]
        section("late_file (B)", e, "\n".join(
            f"{b_file_name(d)}  mtime {datetime.fromtimestamp(self.b_path(d).stat().st_mtime, tz=ZoneInfo(LOCAL_TZ)):%Y-%m-%d %H:%M %z}"
            for d in around))

        e = self.event("bad_price", "A")
        section("bad_price (A)", e, json.dumps(self.a_item(e["date"], e["store_product_id"]), ensure_ascii=False, indent=2), "json")
        e = self.event("bad_price", "B", ok=lambda e: self.b_path(e["date"]).exists())
        section("bad_price (B)", e, self.b_lines(e["date"], e["store_product_id"]))
        e = self.event("bad_price", "C")
        section("bad_price (C)", e, self.c_query(
            "SELECT * FROM prices WHERE product_id = %s AND updated_at::date BETWEEN %s AND %s ORDER BY id",
            int(e["store_product_id"]), e["date"] - timedelta(days=3), e["date"] + timedelta(days=1)))

        e = self.event("barcode_overwrite", "C")
        section("barcode_overwrite (C)", e, self.c_query(
            "SELECT product_id, barcode, name FROM products WHERE product_id = %s", int(e["store_product_id"])))

        e = self.event("name_variation", "B")
        section("name_variation (B)", e, self.b_lines(e["date"], e["store_product_id"]))
        e = self.event("name_variation", "C")
        section("name_variation (C)", e, self.c_query("SELECT product_id, name, brand FROM products ORDER BY product_id LIMIT 3"))

        e = self.event("name_change", "B", ok=lambda e: all(
            self.b_path(e["date"] - timedelta(days=k)).exists() for k in (0, 1)))
        section("name_change (B)", e, "\n\n".join(
            f"{b_file_name(d)}\n{self.b_lines(d, e['store_product_id'])}" for d in (e["date"] - timedelta(days=1), e["date"])))

        s = self.s
        e = self.event("api_error", "A")
        failing = TestClient(create_app(s.store_a_dir, s.clock_path, s.store_a_api_key, 1.0, 10**9))
        r = failing.get("/v1/products", headers={"X-API-Key": s.store_a_api_key})
        section("api_error (A)", e, f"forced error rate 1.0 -> HTTP {r.status_code} {r.text}\n"
                                   f"configured error rate: {s.store_a_error_rate}")

        e = self.event("rate_limit", "A")
        limited = TestClient(create_app(s.store_a_dir, s.clock_path, s.store_a_api_key, 0.0, s.store_a_rate_limit_per_min))
        codes = [limited.get("/v1/products", params={"size": 1}, headers={"X-API-Key": s.store_a_api_key})
                 for _ in range(s.store_a_rate_limit_per_min + 1)]
        last = codes[-1]
        section("rate_limit (A)", e, f"{len(codes) - 1} requests -> HTTP {codes[-2].status_code}; "
                                    f"request {len(codes)} -> HTTP {last.status_code}, Retry-After: {last.headers.get('Retry-After')}")
        return "\n".join(parts)


def run(s: Settings) -> list[Path]:
    """Write every evidence file and return their paths."""
    if read_clock(s.clock_path) < BACKFILL_END:
        raise RuntimeError("run `make backfill` first")
    ev = Evidence(s)
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}

    files["store_a_page.json"] = json.dumps(ev.a_get(date=str(A_SAMPLE_DATE), page=1, size=100), ensure_ascii=False, indent=2) + "\n"
    for d in B_SAMPLE_DATES:
        head = ev.b_path(d).read_text(encoding="utf-8").splitlines(keepends=True)[:20]
        files[f"store_b_head_{d:%Y%m%d}.csv"] = "".join(head)

    m = pd.read_parquet(s.truth_dir / "store_product_map.parquet")
    with loader.connect(s, readonly=True) as conn:
        null_id = conn.execute("SELECT min(product_id) FROM products WHERE barcode IS NULL").fetchone()[0]
    overwritten = int(ev.event("barcode_overwrite", "C")["store_product_id"])
    first_id = int(m.loc[m["store"] == "C", "store_product_id"].astype(int).min())
    ids = sorted({first_id, null_id, overwritten})
    files["store_c_query.txt"] = (
        ev.c_query("SELECT * FROM products WHERE product_id = ANY(%s) ORDER BY product_id", ids) + "\n\n"
        + ev.c_query("SELECT * FROM prices WHERE product_id = ANY(%s) AND updated_at < %s ORDER BY product_id, id",
                     ids, BACKFILL_END + timedelta(days=1)) + "\n"
    )
    files["chaos_examples.md"] = ev.chaos_examples()

    from simulator.verify import run as verify_run

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ok = verify_run(s)
    if not ok:
        raise RuntimeError("verify failed:\n" + buf.getvalue())
    files["verify_output.txt"] = buf.getvalue()

    paths = []
    for name, content in files.items():
        p = EVIDENCE_DIR / name
        p.write_text(content, encoding="utf-8")
        paths.append(p)
    return paths
