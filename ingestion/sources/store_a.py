"""Store A (MegaMarket): paginated REST API with random server errors and rate limit."""

import time
from datetime import date

import httpx

from ingestion.sources.common import Fetched

RETRYABLE = {429, 500, 502, 503, 504}

class FetchFailed(Exception):
    """A request still failed after all retries."""

def wait_seconds(response: httpx.Response, attempt: int) ->int:
    if response.status_code == 429:
        return int(response.headers.get("Retry-After", "1"))
    return 2 ** (attempt -1)


def get_with_retry(http: httpx.Client, url: str, params: dict, max_attempts: int = 5) -> httpx.Response:
    for attempt in range(1, max_attempts + 1):
        response = http.get(url, params=params)
        if response.status_code not in RETRYABLE:
            return response
        if attempt < max_attempts:
            time.sleep(wait_seconds(response, attempt))
    raise FetchFailed(f"gave up after {max_attempts} attempts: {url} {params}")


PAGE_SIZE = 100

def fetch_a(base_url: str, api_key: str, day: date, max_attempts: int = 5) -> Fetched | None:
    url = f"{base_url}/v1/products"
    pages = []
    with httpx.Client(headers={"X-API-Key": api_key}, timeout=30) as http:
        page = 1
        while True:
            params = {"date": day.isoformat(), "page": page, "size": PAGE_SIZE}
            response = get_with_retry(http, url, params, max_attempts)
            if response.status_code ==404:
                return None
            response.raise_for_status()
            pages.append(response.content)
            if page >= response.json()["total_pages"]:
                break
            page += 1
    return Fetched(content=b"\n".join(pages), ext="jsonl", delivered_at=None)