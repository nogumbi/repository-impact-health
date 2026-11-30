"""A polite HTTP client: identifying User-Agent, rate limit and retries.

Every outbound request in this project goes through ``PoliteClient``, and it
only ever sends GET requests, so the tool is read-only by construction.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from . import USER_AGENT

logger = logging.getLogger(__name__)

RETRY_STATUSES = {429, 500, 502, 503, 504}


class PoliteClient:
    def __init__(
        self,
        min_interval: float = 1.0,
        timeout: float = 60.0,
        retries: int = 3,
        retry_statuses: frozenset[int] = frozenset(RETRY_STATUSES),
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._min_interval = min_interval
        self._retries = retries
        self._retry_statuses = retry_statuses
        self._sleep = sleep
        self._clock = clock
        self._last_request = -float("inf")
        self._lock = threading.Lock()
        self._client = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )

    def get(self, url: str, params: Mapping[str, Any] | None = None) -> httpx.Response:
        for attempt in range(self._retries + 1):
            self._wait_for_slot()
            try:
                response = self._client.get(url, params=params)
            except httpx.TransportError as exc:
                if attempt == self._retries:
                    raise
                logger.warning("GET %s failed (%s); retrying", url, exc)
                self._backoff(attempt, None)
                continue
            if response.status_code in self._retry_statuses and attempt < self._retries:
                logger.warning("GET %s returned %s; retrying", url, response.status_code)
                self._backoff(attempt, response.headers.get("Retry-After"))
                continue
            response.raise_for_status()
            return response
        raise RuntimeError("unreachable")  # pragma: no cover

    def close(self) -> None:
        self._client.close()

    def _wait_for_slot(self) -> None:
        with self._lock:
            wait = self._last_request + self._min_interval - self._clock()
            if wait > 0:
                self._sleep(wait)
            self._last_request = self._clock()

    def _backoff(self, attempt: int, retry_after: str | None) -> None:
        delay = 2.0 * (2**attempt)
        if retry_after and retry_after.isdigit():
            delay = max(delay, float(retry_after))
        self._sleep(min(delay, 60.0))
