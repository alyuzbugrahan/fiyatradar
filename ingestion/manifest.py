"""Landing keys and the append-only manifest."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime

MANIFEST_PREFIX = "_manifest"


def content_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def landing_key(store: str, day: date, ingested_at: datetime, digest: str, ext: str) -> str:
    stamp = ingested_at.strftime("%Y%m%dT%H%M%SZ")
    return f"store={store}/date={day.isoformat()}/{stamp}_{digest[:12]}.{ext}"


@dataclass(frozen=True)
class ManifestRecord:
    store: str
    date: str                               #store day, YYY--MM--DD
    status: str                             #"complete" or "partial"
    ingested_at: str                        #UTC, ISO 8601
    content_hash: str | None = None
    landing_key: str | None = None
    size_bytes: str | None = None
    delivered_at: str | None = None         #when the source made the data available, if knowm
