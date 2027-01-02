"""Coverage report: which (store, day) pairs are not complete in the landing zone."""

from __future__ import annotations

import argparse
from datetime import date, timedelta

from ingestion import manifest, storage
from ingestion.config import load_settings
from ingestion.manifest import ManifestRecord

STORES = ["A", "B", "C"]


def day_status(records: list[ManifestRecord]) -> str:
    if manifest.current_record(records) is not None:
        return "complete"
    return "partial" if records else "missing"


def main() -> None:
    parser = argparse.ArgumentParser(description="List the store days that are not complete.")
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    settings = load_settings()
    client = storage.make_client(settings)

    total = (args.end - args.start).days + 1
    for store in STORES:
        gaps = []
        for offset in range(total):
            day = args.start + timedelta(days=offset)
            status = day_status(manifest.read_records(client, settings.landing_bucket, store, day))
            if status != "complete":
                gaps.append(f"  {day} {status}")
        print(f"{store}: {total - len(gaps)}/{total} complete")
        for gap in gaps:
            print(gap)


if __name__ == "__main__":
    main()