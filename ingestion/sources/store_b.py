"""Store B (Ucuzal): one csv file per day, dropped into a folder."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from ingestion.sources.common import Fetched


def fetch_b(drop_dir: Path, day: date, as_of: datetime | None = None) -> Fetched | None:
    path = drop_dir / f"ucuzal_fiyat_{day:%Y%m%d}.csv"
    if not path.exists():
        return None
    delivered_at = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    if as_of is not None and delivered_at > as_of:
        return None
    return Fetched(content=path.read_bytes(), ext="csv", delivered_at=delivered_at)
