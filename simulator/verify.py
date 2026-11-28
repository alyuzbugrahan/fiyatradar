"""Reproducibility check: identical seeds must give identical stores, a different seed different ones."""

from __future__ import annotations

import hashlib
import json
import tempfile
from datetime import date
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient
from psycopg import sql

from simulator.config.settings import BACKFILL_END, BACKFILL_START, Settings
from simulator.engine import Simulator
from simulator.stores.store_a_api.app import create_app
from simulator.stores.store_c_postgres import loader

A_SAMPLE_DATES = [BACKFILL_START, date(2026, 7, 15), date(2026, 8, 30), date(2026, 10, 10), BACKFILL_END]


def _sha(chunks) -> str:
    h = hashlib.sha256()
    for c in chunks:
        h.update(c if isinstance(c, bytes) else str(c).encode())
    return h.hexdigest()[:16]


def fingerprints(s: Settings) -> dict[str, str]:
    """Content hashes of every store output of one run (plus ground truth)."""
    b_files = sorted(s.store_b_dir.glob("*.csv"))
    b = _sha(x for f in b_files for x in (f.name, f.read_bytes(), int(f.stat().st_mtime)))

    client = TestClient(create_app(s.store_a_dir, s.clock_path, s.store_a_api_key, 0.0, 10**9))
    pages = []
    for d in A_SAMPLE_DATES:
        page, total = 1, 1
        while page <= total:
            body = client.get("/v1/products", params={"date": str(d), "page": page},
                              headers={"X-API-Key": s.store_a_api_key}).json()
            pages.append(json.dumps(body, sort_keys=True))
            total, page = body["total_pages"], page + 1
    a = _sha(pages)

    with loader.connect(s) as conn:
        c = _sha(
            row for q in ("SELECT * FROM products ORDER BY product_id", "SELECT * FROM prices ORDER BY id")
            for row in conn.execute(q).fetchall()
        )
    truth = _sha(pd.read_parquet(f).to_csv(index=False) for f in sorted(s.truth_dir.glob("*.parquet")))
    return {"A responses": a, "B files": b, "C tables": c, "ground truth": truth}


def run(base: Settings) -> bool:
    """Backfill three isolated runs (seed, seed, seed+1) and compare their fingerprints. Prints a report."""
    runs = {"run 1": base.seed, "run 2": base.seed, "other seed": base.seed + 1}
    results: dict[str, dict[str, str]] = {}
    with tempfile.TemporaryDirectory() as tmp, loader.connect(base, autocommit=True) as admin:
        try:
            for i, (name, seed) in enumerate(runs.items(), start=1):
                db = f"{base.store_c_db}_verify_{i}"
                admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(db)))
                admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db)))
                s = base.with_(seed=seed, output_root=Path(tmp) / f"run{i}", store_c_db=db)
                Simulator(s).backfill()
                results[name] = fingerprints(s)
        finally:
            for i in range(1, len(runs) + 1):
                admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(f"{base.store_c_db}_verify_{i}")))

    ok = True
    print(f"{'component':<14} {'run 1 (seed ' + str(base.seed) + ')':<20} {'run 2 (same seed)':<20} "
          f"{'seed ' + str(base.seed + 1):<20} result")
    for comp in results["run 1"]:
        r1, r2, r3 = (results[n][comp] for n in runs)
        same, differs = r1 == r2, r1 != r3
        ok &= same and differs
        verdict = ("OK" if same and differs else "FAIL") + f" (same seed {'identical' if same else 'DIFFERENT'}, " \
                  f"other seed {'different' if differs else 'IDENTICAL'})"
        print(f"{comp:<14} {r1:<20} {r2:<20} {r3:<20} {verdict}")
    print("verify:", "PASSED" if ok else "FAILED")
    return ok
