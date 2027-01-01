"""Land one fetched store_day into the landing zone, idempotently."""

from __future__ import annotations

from datetime import date, datetime

from ingestion import manifest, storage
from ingestion.manifest import ManifestRecord
from ingestion.sources.common import Fetched


def land(client, bucket: str, store: str, day: date, fetched: Fetched  | None, now: datetime) ->str:
    """Return "missing", "unchanged" or "landed"."""
    if fetched is None:
        return "missing"

    digest = manifest.content_hash(fetched.content)
    records = manifest.read_records(client, bucket, store, day)
    if manifest.is_unchanged(records, digest):
        return "unchanged"

    key = manifest.landing_key(store, day, now, digest, fetched.ext)
    storage.put_bytes(client, bucket, key, fetched.content)
    manifest.write_record(client, bucket, ManifestRecord(
        store=store,
        date=day.isoformat(),
        status="complete",
        ingested_at=now.isoformat(),
        content_hash=digest,
        landing_key=key,
        size_bytes=len(fetched.content),
        delivered_at=fetched.delivered_at.isoformat() if fetched.delivered_at else None,
    ))
    return "landed"

def record_partial(client, bucket: str, store: str, day: date, now: datetime) -> str:
    """Log an incomplete fetch. No data is landed, so the day still count as missing."""
    manifest.write_record(client, bucket, ManifestRecord(
        store=store,
        date=day.isoformat(),
        status="partial",
        ingested_at=now.isoformat(),
    ))
    return "partial"