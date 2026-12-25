"""Comman-line entry point: ingest one store for a range of days."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from ingestion import storage
from ingestion.config import load_settings
from ingestion.land import land
from ingestion.sources.store_b import fetch_b


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest store data into the landing zone.")
    parser.add_argument("--store", choices=["B"], required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, help="defaults to --start")
    parser.add_argument("--as-of", type=datetime.fromisoformat,
                        help="simulated 'now' with timezone, e.g. 2026-10-11T07:00+03:00")
    args = parser.parse_args()
    if args.as_of is not None and args.as_of.tzinfo is None:
        parser.error("--as-of needs a timezone, e.g. 2026-10-11T07:00+03:00")
    return args


def main() -> None:
    args = parse_args()
    settings = load_settings()
    client = storage.make_client(settings)
    storage.ensure_bucket(client, settings.landing_bucket, settings.landing_region)

    counts = Counter()
    day = args.start   
    while day <= (args.end or args.start):
        fetched = fetch_b(settings.store_b_drop_dir, day, args.as_of)
        result = land(client, settings.landing_bucket, args.store, day, fetched, datetime.now(timezone.utc))
        counts[result] += 1
        day += timedelta(days=1)
    print(dict(counts))


if __name__ =="__main__":
    main()