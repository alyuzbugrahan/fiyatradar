"""Store A (MegaMarket): paginated REST API with random server errors and rate limit."""

from __future__ import annotations

import time

import httpx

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