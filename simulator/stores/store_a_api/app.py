"""Store A "MegaMarket" REST API.

Serves the pre-rendered daily snapshots written by the simulator and the simulated clock. It depends only
on FastAPI and the standard library so it runs in a slim container.

Transport chaos is deliberately non-deterministic: random HTTP 500s and a per-key rate limit.
"""

from __future__ import annotations

import json
import math
import os
import random
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import date
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query

RATE_WINDOW_S = 60


@lru_cache(maxsize=8)
def _load(path: str, mtime_ns: int) -> dict:
    # Keyed on mtime so a re-rendered snapshot is picked up without restarting the API.
    return json.loads(Path(path).read_text(encoding="utf-8"))


def create_app(snapshot_dir: Path, clock_path: Path, api_key: str, error_rate: float, rate_limit_per_min: int) -> FastAPI:
    app = FastAPI(title="MegaMarket API", version="1.0")
    hits: dict[str, deque[float]] = defaultdict(deque)
    lock = threading.Lock()

    def current_date() -> date | None:
        try:
            return date.fromisoformat(json.loads(clock_path.read_text())["current_date"])
        except FileNotFoundError:
            return None

    def snapshot(d: date) -> dict | None:
        path = snapshot_dir / f"megamarket_{d:%Y%m%d}.json"
        try:
            return _load(str(path), path.stat().st_mtime_ns)
        except FileNotFoundError:
            return None

    def check_rate(key: str) -> None:
        now = time.monotonic()
        with lock:
            q = hits[key]
            while q and now - q[0] >= RATE_WINDOW_S:
                q.popleft()
            if len(q) >= rate_limit_per_min:
                retry = max(1, math.ceil(RATE_WINDOW_S - (now - q[0])))
                raise HTTPException(429, "Rate limit exceeded", headers={"Retry-After": str(retry)})
            q.append(now)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/v1/products")
    def products(
        day: date | None = Query(None, alias="date"),
        page: int = Query(1, ge=1),
        size: int = Query(100, ge=1, le=100),
        x_api_key: str | None = Header(None),
    ) -> dict:
        if x_api_key is None or not secrets.compare_digest(x_api_key, api_key):
            raise HTTPException(401, "Missing or invalid X-API-Key")
        check_rate(x_api_key)
        if random.random() < error_rate:
            raise HTTPException(500, "Internal server error")
        today = current_date()
        if today is None:
            raise HTTPException(404, "No data available yet")
        d = day or today
        if d > today:
            raise HTTPException(404, f"{d} is after the current date {today}; data is not available yet")
        snap = snapshot(d)
        if snap is None:
            raise HTTPException(404, f"No data for {d}")
        until = snap.get("unavailable_until")
        if until and today < date.fromisoformat(until):
            raise HTTPException(503, "Service temporarily unavailable")
        items = snap["items"]
        return {
            "date": d.isoformat(),
            "page": page,
            "size": size,
            "total_items": len(items),
            "total_pages": math.ceil(len(items) / size),
            "items": items[(page - 1) * size: page * size],
        }

    return app


def app_from_env() -> FastAPI:
    """Factory for `uvicorn --factory`; all configuration comes from the environment."""
    env = os.environ
    return create_app(
        snapshot_dir=Path(env["STORE_A_SNAPSHOT_DIR"]),
        clock_path=Path(env["STORE_A_CLOCK_PATH"]),
        api_key=env["STORE_A_API_KEY"],
        error_rate=float(env["STORE_A_ERROR_RATE"]),
        rate_limit_per_min=int(env["STORE_A_RATE_LIMIT_PER_MIN"]),
    )
