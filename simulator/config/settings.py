"""Simulator configuration.

Runtime values (hosts, ports, credentials, output paths, seed) come from the environment / `.env`.
Domain constants that the spec fixes (simulation horizon, backfill window, store levels) live here
because they define the simulated world rather than the deployment.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]

# Price paths are planned over this fixed horizon so any single day is computable on its own.
HORIZON_START = date(2026, 1, 1)
HORIZON_END = date(2027, 12, 31)
# Backfill window is fixed (never relative to "today") so every run yields the same history.
BACKFILL_START = date(2026, 6, 1)
BACKFILL_END = date(2026, 11, 27)

LOCAL_TZ = "Europe/Istanbul"
STORES = ("A", "B", "C")
STORE_LEVEL = {"A": 1.00, "B": 0.95, "C": 1.05}

SEED_PRODUCTS_PATH = REPO_ROOT / "simulator" / "seed" / "products.parquet"
HIDDEN_EVENTS_PATH = REPO_ROOT / "simulator" / "config" / "hidden_events.yaml"


@dataclass(frozen=True)
class Settings:
    seed: int
    output_root: Path
    store_a_host: str
    store_a_port: int
    store_a_api_key: str
    store_a_error_rate: float
    store_a_rate_limit_per_min: int
    store_c_host: str
    store_c_port: int
    store_c_db: str
    store_c_admin_user: str
    store_c_admin_password: str
    store_c_readonly_user: str
    store_c_readonly_password: str
    off_search_url: str
    off_sister_urls: tuple[str, ...]
    off_cleaning_url: str
    off_user_agent: str
    hidden_events_path: Path = HIDDEN_EVENTS_PATH

    @property
    def truth_dir(self) -> Path:
        return self.output_root / "simulator" / "_truth"

    @property
    def clock_path(self) -> Path:
        return self.output_root / "simulator" / "state" / "clock.json"

    @property
    def store_a_dir(self) -> Path:
        return self.output_root / "data" / "store_a"

    @property
    def store_b_dir(self) -> Path:
        return self.output_root / "data" / "drop" / "ucuzal"

    def with_(self, **changes) -> "Settings":
        """Return a copy with some fields replaced (used by `verify` to build isolated runs)."""
        return replace(self, **changes)

    def pg_dsn(self, readonly: bool = False, db: str | None = None) -> str:
        user, pwd = (
            (self.store_c_readonly_user, self.store_c_readonly_password)
            if readonly
            else (self.store_c_admin_user, self.store_c_admin_password)
        )
        return (
            f"host={self.store_c_host} port={self.store_c_port} dbname={db or self.store_c_db} "
            f"user={user} password={pwd}"
        )


def _env(name: str) -> str:
    value = os.environ.get(name)
    if value is None or value == "":
        raise RuntimeError(f"{name} is not set. Copy .env.example to .env and fill it in.")
    return value


def load_settings() -> Settings:
    """Load settings from the process environment, with `.env` at the repo root as the source of defaults."""
    load_dotenv(REPO_ROOT / ".env")
    root = Path(_env("OUTPUT_ROOT"))
    return Settings(
        seed=int(_env("SEED")),
        output_root=root if root.is_absolute() else (REPO_ROOT / root).resolve(),
        store_a_host=_env("STORE_A_HOST"),
        store_a_port=int(_env("STORE_A_PORT")),
        store_a_api_key=_env("STORE_A_API_KEY"),
        store_a_error_rate=float(_env("STORE_A_ERROR_RATE")),
        store_a_rate_limit_per_min=int(_env("STORE_A_RATE_LIMIT_PER_MIN")),
        store_c_host=_env("STORE_C_HOST"),
        store_c_port=int(_env("STORE_C_PORT")),
        store_c_db=_env("STORE_C_DB"),
        store_c_admin_user=_env("STORE_C_ADMIN_USER"),
        store_c_admin_password=_env("STORE_C_ADMIN_PASSWORD"),
        store_c_readonly_user=_env("STORE_C_READONLY_USER"),
        store_c_readonly_password=_env("STORE_C_READONLY_PASSWORD"),
        off_search_url=_env("OFF_SEARCH_URL"),
        off_sister_urls=tuple(u.strip() for u in _env("OFF_SISTER_URLS").split(",") if u.strip()),
        off_cleaning_url=_env("OFF_CLEANING_URL"),
        off_user_agent=_env("OFF_USER_AGENT"),
    )
