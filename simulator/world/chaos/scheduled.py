"""Scheduled chaos events loaded from `simulator/config/hidden_events.yaml`.

Each event has id, date, store, type and details. The type selects a handler that changes one store's
output at a defined stage (A snapshot, B file bytes, C price rows). A missing file means no events.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import yaml

from simulator.world.chaos.public import Event
from simulator.world.rng import rng


class ScheduledEvents:
    def __init__(self, seed: int, events: list[dict]):
        self.seed = seed
        self.events = [{**e, "date": date.fromisoformat(str(e["date"])), "store": str(e["store"]).upper()} for e in events]
        unknown = {e["type"] for e in self.events} - set(_HANDLERS)
        if unknown:
            raise ValueError(f"no handler for scheduled event type(s): {sorted(unknown)}")

    @classmethod
    def load(cls, seed: int, path: Path) -> "ScheduledEvents":
        if not path.exists():
            return cls(seed, [])
        return cls(seed, (yaml.safe_load(path.read_text()) or {}).get("events", []))

    def _on(self, store: str, stage: str, d: date) -> list[dict]:
        """Events of a store whose handler runs at `stage` and that are in effect on day d."""
        out = []
        for e in self.events:
            h_stage, persistent, _ = _HANDLERS[e["type"]]
            if e["store"] == store and h_stage == stage and (e["date"] <= d if persistent else e["date"] == d):
                out.append(e)
        return out

    def a_payload(self, d: date, payload: dict) -> dict:
        for e in self._on("A", "a_payload", d):
            payload = _HANDLERS[e["type"]][2](self, e, d, payload)
        return payload

    def b_bytes(self, d: date, text: str) -> bytes:
        """Encode day d's B file; handlers may change the encoding or the bytes."""
        encoding = "utf-8"
        for e in self._on("B", "b_bytes", d):
            text, encoding = _HANDLERS[e["type"]][2](self, e, d, (text, encoding))
        return text.encode(encoding, errors="replace")

    def c_rows(self, d: date, rows: pd.DataFrame) -> pd.DataFrame:
        for e in self._on("C", "c_rows", d):
            rows = _HANDLERS[e["type"]][2](self, e, d, rows)
        return rows

    def log(self, start: date, end: date) -> list[Event]:
        return [Event(str(e["id"]), e["store"], e["date"], e["type"], None, dict(e.get("details") or {}))
                for e in self.events if start <= e["date"] <= end]


def _a_unavailable(ev: ScheduledEvents, e: dict, d: date, payload: dict) -> dict:
    # The API refuses this date until the clock has moved past it.
    return {**payload, "unavailable_until": str(e["date"] + timedelta(days=1))}


def _a_decimal_lira(ev: ScheduledEvents, e: dict, d: date, payload: dict) -> dict:
    items = [
        {**it,
         "price_kurus": it["price_kurus"] / 100,
         "campaign_price_kurus": None if it["campaign_price_kurus"] is None else it["campaign_price_kurus"] / 100}
        for it in payload["items"]
    ]
    return {**payload, "items": items}


def _b_cp1254(ev: ScheduledEvents, e: dict, d: date, state: tuple[str, str]) -> tuple[str, str]:
    return state[0], "cp1254"


def _b_cut(ev: ScheduledEvents, e: dict, d: date, state: tuple[str, str]) -> tuple[str, str]:
    text, encoding = state
    lines = text.splitlines(keepends=True)
    header, rows = lines[0], lines[1:]
    keep = max(1, round(len(rows) * 0.4))
    last = rows[keep - 1].rstrip("\n")
    return header + "".join(rows[:keep - 1]) + last[: len(last) // 2], encoding


def _c_repeat_rows(ev: ScheduledEvents, e: dict, d: date, rows: pd.DataFrame) -> pd.DataFrame:
    n_products = rows.attrs.get("n_products", len(rows))
    k = min(len(rows), max(1, round(n_products * 0.03)))
    pick = rng(ev.seed, "scheduled", e["id"]).choice(len(rows), size=k, replace=False)
    out = pd.concat([rows, rows.iloc[sorted(pick)]])
    return out.sort_values(["updated_at", "product_id"], kind="stable").reset_index(drop=True)


# type -> (stage, persists after its date, handler)
_HANDLERS = {
    "api_outage": ("a_payload", False, _a_unavailable),
    "unit_change": ("a_payload", True, _a_decimal_lira),
    "encoding_change": ("b_bytes", False, _b_cp1254),
    "truncated_file": ("b_bytes", False, _b_cut),
    "duplicate_rows": ("c_rows", False, _c_repeat_rows),
}
