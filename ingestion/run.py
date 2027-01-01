"""Comman-line entry point: ingest one store for a range of days."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from ingestion import storage
from ingestion.config import IngestionSettings, load_settings
from ingestion.land import land, record_partial
from ingestion.sources.common import Fetched
from ingestion.sources.store_a import FetchFailed, fetch_a
from ingestion.sources.store_b import fetch_b
from ingestion.sources.store_c import fetch_c


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest store data into the landing zone.")
    parser.add_argument("--store", choices=["A", "B", "C"], required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, help="defaults to --start")
    parser.add_argument("--as-of", type=datetime.fromisoformat,
                        help="simulated 'now' with timezone, e.g. 2026-10-11T07:00+03:00")
    parser.add_argument("--max-attempts", type=int, default=5, help="store A: tries per request")
    args = parser.parse_args()
    if args.as_of is not None and args.as_of.tzinfo is None:
        parser.error("--as-of needs a timezone, e.g. 2026-10-11T07:00+03:00")
    return args

def fetch_day(settings: IngestionSettings, args: argparse.Namespace, day: date) -> Fetched | None:
    if args.store == "A":
        return fetch_a(settings.store_a_base_url, settings.store_a_api_key, day, args.max_attempts)
    if args.store == "B":
        return fetch_b(settings.store_b_drop_dir, day, args.as_of)
    return fetch_c(settings.store_c_dsn, day)

def main() -> None:
    args = parse_args()
    settings = load_settings()
    client = storage.make_client(settings)
    storage.ensure_bucket(client, settings.landing_bucket, settings.landing_region)

    counts = Counter()
    day = args.start   
    while day <= (args.end or args.start):
        try:
            fetched = fetch_day(settings, args, day)
        except FetchFailed:
            result = record_partial(client, settings.landing_bucket, args.store, day, datetime.now(timezone.utc))
        else:
            result = land(client, settings.landing_bucket, args.store, day, fetched, datetime.now(timezone.utc))
        print(day, result, flush=True)
        counts[result] += 1
        day += timedelta(days=1)
    print(dict(counts))


if __name__ =="__main__":
    main()