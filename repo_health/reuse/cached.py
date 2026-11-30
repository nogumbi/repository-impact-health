"""Caching and request budgets for any ReuseSource (a decorator)."""

from __future__ import annotations

from collections.abc import Sequence

from ..storage import Storage
from .base import QuotaExhausted, ReuseSource, Work


class CachedSource(ReuseSource):
    """Wraps a source: answers repeat queries from SQLite and caps new requests.

    Because results are cached, a run that stops on a quota resumes on the
    next run without repeating any request.
    """

    def __init__(self, inner: ReuseSource, storage: Storage, max_requests: int | None = None) -> None:
        self.inner = inner
        self.name = inner.name
        self.max_phrases_per_query = inner.max_phrases_per_query
        self.searches_full_text = inner.searches_full_text
        self.searches_identifiers = inner.searches_identifiers
        self._storage = storage
        self._budget = max_requests
        self.network_queries = 0
        self.cached_queries = 0

    def search(self, phrases: Sequence[str]) -> list[Work]:
        key = "\n".join(sorted(phrases))
        cached = self._storage.cached_response(self.name, key)
        if cached is not None:
            self.cached_queries += 1
            return [Work.from_dict(w) for w in cached]
        if self._budget is not None and self.network_queries >= self._budget:
            raise QuotaExhausted(
                f"The run's request budget ({self._budget} new queries) for {self.name} was reached. "
                "Run find-reuse again to continue; finished queries are cached."
            )
        works = self.inner.search(phrases)
        self.network_queries += 1
        self._storage.cache_response(self.name, key, [w.to_dict() for w in works])
        return works
