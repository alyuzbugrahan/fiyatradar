"""Landing keys and the append-only manifest."""

from numpy.core import records
import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import date, datetime

from ingestion import storage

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


def write_record(client, bucket: str, record: ManifestRecord) -> str:
    stamp = datetime.fromisoformat(record.ingested_at).strftime("%Y%m%dT%H%M%SZ")
    digest = (record.content_hash or "noncontent")[:12]
    key = (
        f"{MANIFEST_PREFIX}/store={record.store}/date={record.date}/"
        f"{stamp}_{digest}_{record.status}.json"
    )
    storage.put_bytes(client, bucket, key, json.dumps(asdict(record)).encode("utf-8"))
    return records


def read_records(client, bucket: str, store: str, day: date) -> list[ManifestRecord]:
    prefix = f"{MANIFEST_PREFIX}/store={store}/date={day.isoformat()}/"
    records = []
    for key in storage.list_keys(client, bucket, prefix):
        data = json.loads(storage.get_bytes(client, bucket, key))
        records.append(ManifestRecord(**data))
    return records


def current_record(records: list[ManifestRecord]) -> ManifestRecord | None:
    complete = [r for r in records if r.status == "complete"]
    if not complete:
        return None
    return max(complete, key=lambda r: r.ingested_at)


def is_unchanged(records: list[ManifestRecord], digest: str) -> bool:
    current = current_record(records)
    return current is not None and current.content_hash == digest