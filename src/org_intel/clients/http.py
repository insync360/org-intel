"""One function every model client uses to send a request:
cache lookup -> POST -> retry with backoff on 429 / server errors / timeouts -> save to cache.
"""

import time
from collections.abc import Callable
from typing import Any

import httpx

from org_intel.clients.cache import DiskCache, cache_key

RETRY_STATUSES = {429, 500, 502, 503, 504}


class ModelApiError(RuntimeError):
    """The model API returned an error we can't recover from."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status

    @property
    def refused_content(self) -> bool:
        """M12.1: the model's safety screening rejected this input (HTTP 422). Other inputs may still pass."""
        return self.status == 422 and "safety" in str(self).lower()


class CachedPoster:
    def __init__(
        self,
        client: httpx.Client,
        cache: DiskCache,
        max_retries: int,
        backoff_seconds: float,
        sleep: Callable[[float], None] = time.sleep,
        read_cache: bool = True,
    ) -> None:
        self._client = client
        self.cache = cache
        self._max_retries = max_retries
        self._backoff = backoff_seconds
        self._sleep = sleep
        self.read_cache = read_cache  # M8: False = always call the API (latency runs); responses are still saved
        self.retries = 0  # waits after HTTP 429 / 5xx so far (latency runs report them)

    def post(self, url: str, payload: dict[str, Any]) -> Any:
        key = cache_key(url, payload)
        if not self.read_cache:
            self.cache.misses += 1  # a real call: counted as "new" so the run's API-call line stays true
        cached = self.cache.get(key) if self.read_cache else None
        if cached is not None:
            return cached
        data = self._post_with_retry(url, payload)
        self.cache.put(key, url, payload, data)
        return data

    def _post_with_retry(self, url: str, payload: dict[str, Any]) -> Any:
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.post(url, json=payload)
            except httpx.TimeoutException:  # M12.2: a slow reply is retried like a 503; the last one still raises
                if attempt == self._max_retries:
                    raise
                self.retries += 1
                self._sleep(self._backoff * (2**attempt))
                continue
            if response.status_code == 200:
                return response.json()
            if response.status_code not in RETRY_STATUSES or attempt == self._max_retries:
                raise ModelApiError(
                    f"{url} -> HTTP {response.status_code}: {response.text[:500]}", response.status_code
                )
            self.retries += 1
            self._sleep(self._wait_seconds(response, attempt))
        raise AssertionError("unreachable")

    def _wait_seconds(self, response: httpx.Response, attempt: int) -> float:
        """Use the server's Retry-After if given, else 2s, 4s, 8s, ..."""
        retry_after = response.headers.get("Retry-After")
        if retry_after and retry_after.replace(".", "", 1).isdigit():
            return float(retry_after)
        return self._backoff * (2**attempt)
