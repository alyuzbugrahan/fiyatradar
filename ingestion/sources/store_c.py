"""Store C (Kasa): price change log in Postgres, read one day at a time."""

from __future__ import annotations

from datetime import date, timedelta

import psycopg

from ingestion.sources.common import Fetched

LATEST_SQL = "SELECT max(updated_at) FROM prices"

# updated_at is Istanbul local time without a time zone, so plain dates are already Istanbul days.
DAY_SQL = """
    COPY (
        SELECT * FROM prices
        WHERE updated_at >= %s AND updated_at < %s
        ORDER BY id
    ) TO STDOUT WITH (FORMAT csv, HEADER)
"""


def fetch_c(dsn: str, day: date) -> Fetched | None:
    with psycopg.connect(dsn) as conn:
        latest = conn.execute(LATEST_SQL).fetchone()[0]
        if latest is None or latest.date() < day:
            return None
        with conn.cursor().copy(DAY_SQL, (day, day + timedelta(days=1))) as copy:
            content = b"".join(copy)
    return Fetched(content=content, ext="csv", delivered_at=None)