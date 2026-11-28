"""Simulated clock persisted in `simulator/state/clock.json`."""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path

from simulator.config.settings import BACKFILL_START

# Before any day has been generated the clock sits on the day before the backfill window.
INITIAL_DATE = BACKFILL_START - timedelta(days=1)


def read_clock(path: Path) -> date:
    try:
        return date.fromisoformat(json.loads(path.read_text())["current_date"])
    except FileNotFoundError:
        return INITIAL_DATE


def write_clock(path: Path, d: date) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"current_date": d.isoformat()}) + "\n")
    os.replace(tmp, path)  # atomic, and visible through the API container's directory mount
