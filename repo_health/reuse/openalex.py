"""OpenAlex source. Free, no key needed; an optional key raises the daily budget.

Searches title, abstract and (where OpenAlex has it) full text, so it is the
only source that can find handles cited in the body of a paper.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from collections.abc import Callable, Sequence
from typing import Any

import httpx

from ..http import PoliteClient
from .base import QuotaExhausted, ReuseSource, Work

logger = logging.getLogger(__name__)

API_URL = "https://api.openalex.org/works"
SELECT = "id,doi,title,publication_year,type,primary_location,locations,abstract_inverted_index"


def abstract_from_inverted_index(index: dict[str, list[int]] | None) -> str:
    if not index:
        return ""
    positions = {pos: word for word, places in index.items() for pos in places}
    return " ".join(positions[i] for i in sorted(positions))


def budget_spent(response: httpx.Response) -> bool:
    """True when a 429 is the daily budget running out, not a per-second limit."""
    remaining = response.headers.get("x-ratelimit-remaining-usd")
    cost = response.headers.get("x-ratelimit-cost-required-usd") or "0.001"
    try:
        return remaining is not None and float(remaining) < float(cost)
    except ValueError:
        return False


def quote(phrase: str) -> str:
    return '"' + phrase.replace('"', " ").strip() + '"'


class OpenAlexSource(ReuseSource):
    name = "openalex"
    max_phrases_per_query = 40
    searches_full_text = True
    searches_identifiers = True

    def __init__(
        self,
        http: PoliteClient | None = None,
        api_key: str | None = None,
        per_page: int = 100,
        max_pages: int = 5,
        rate_limit_retries: int = 3,
        sleep: Callable[[float], None] = time.sleep,
        wait_for_budget: bool = False,
        clock: Callable[[], float] = time.time,
    ) -> None:
        """``wait_for_budget``: when the daily budget is spent, sleep until
        OpenAlex says it resets and carry on, instead of stopping. Short rate
        limits and network errors are then also retried until they clear."""
        # 429s are handled here, where the budget headers can be read.
        self._http = http or PoliteClient(min_interval=1.0, retry_statuses=frozenset({500, 502, 503, 504}))
        self._api_key = api_key
        self._per_page = per_page
        self._max_pages = max_pages
        self._rate_limit_retries = rate_limit_retries
        self._sleep = sleep
        self._wait = wait_for_budget
        self._clock = clock

    def search(self, phrases: Sequence[str]) -> list[Work]:
        params: dict[str, Any] = {
            "search": " OR ".join(quote(p) for p in phrases),
            "per-page": self._per_page,
            "select": SELECT,
        }
        if self._api_key:
            params["api_key"] = self._api_key
        works: list[Work] = []
        for page in range(1, self._max_pages + 1):
            data = self._get({**params, "page": page})
            works.extend(self._to_work(item) for item in data.get("results", []))
            if len(works) >= data.get("meta", {}).get("count", 0):
                break
        return works

    def _get(self, params: dict[str, Any]) -> dict[str, Any]:
        attempt = 0
        while True:
            try:
                return self._http.get(API_URL, params=params).json()
            except httpx.HTTPStatusError as exc:
                response = exc.response
                if response.status_code != 429 and not (self._wait and response.status_code >= 500):
                    raise
                if response.status_code == 429 and budget_spent(response):
                    if not self._wait:
                        raise QuotaExhausted(
                            "OpenAlex daily budget used up. Set OPENALEX_API_KEY or run again tomorrow; "
                            "finished queries are cached."
                        ) from exc
                    self._wait_for_reset(response)
                    continue
                attempt += 1
                if attempt > self._rate_limit_retries and not self._wait:
                    raise QuotaExhausted("OpenAlex kept rate limiting; finished queries are cached.") from exc
                # A short term rate limit (or a server error while waiting): back off and retry.
                self._sleep(min(300.0, 5.0 * attempt))
            except httpx.TransportError:
                if not self._wait:
                    raise
                attempt += 1
                logger.warning("Network error talking to OpenAlex; retrying in %s s", min(300, 30 * attempt))
                self._sleep(min(300.0, 30.0 * attempt))

    def _wait_for_reset(self, response: httpx.Response) -> None:
        reset = response.headers.get("x-ratelimit-reset", "")
        delay = (float(reset) if reset.isdigit() else 3600.0) + 60.0
        resume = datetime.now() + timedelta(seconds=delay)
        logger.warning(
            "OpenAlex daily budget used up; waiting %.1f hours until %s, then continuing.",
            delay / 3600, resume.strftime("%Y-%m-%d %H:%M"),
        )
        # Sleep in short steps against the wall clock, so a laptop that sleeps
        # overnight resumes on time instead of extending the wait.
        target = self._clock() + delay
        while (remaining := target - self._clock()) > 0:
            self._sleep(min(300.0, remaining))

    def _to_work(self, item: dict[str, Any]) -> Work:
        primary = item.get("primary_location") or {}
        urls = tuple(
            u for loc in item.get("locations") or [] for u in (loc.get("landing_page_url"), loc.get("pdf_url")) if u
        )
        doi = (item.get("doi") or "").removeprefix("https://doi.org/")
        return Work(
            source=self.name,
            work_id=item.get("id", ""),
            title=item.get("title") or "",
            abstract=abstract_from_inverted_index(item.get("abstract_inverted_index")),
            year=item.get("publication_year"),
            link=(f"https://doi.org/{doi}" if doi else primary.get("landing_page_url") or item.get("id", "")),
            doi=doi,
            type=item.get("type") or "",
            urls=urls,
        )
