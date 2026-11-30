"""Crossref source. Free, no key. Searches bibliographic metadata only.

Crossref's search is fuzzy, so every result is verified by the finder: only
works whose title or abstract contain the exact resource title count.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from html import unescape
from typing import Any

from ..http import PoliteClient
from .base import ReuseSource, Work

API_URL = "https://api.crossref.org/works"
SELECT = "DOI,title,abstract,issued,type,URL"


def strip_jats(text: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", text)).split())


class CrossrefSource(ReuseSource):
    name = "crossref"
    max_phrases_per_query = 1
    searches_full_text = False
    searches_identifiers = False

    def __init__(self, http: PoliteClient | None = None, rows: int = 20) -> None:
        # The public pool allows one request per second.
        self._http = http or PoliteClient(min_interval=1.0)
        self._rows = rows

    def search(self, phrases: Sequence[str]) -> list[Work]:
        works: list[Work] = []
        for phrase in phrases:
            params = {"query.bibliographic": phrase, "rows": self._rows, "select": SELECT}
            items = self._http.get(API_URL, params=params).json()["message"]["items"]
            works.extend(self._to_work(item) for item in items)
        return works

    def _to_work(self, item: dict[str, Any]) -> Work:
        parts = (item.get("issued") or {}).get("date-parts") or [[None]]
        doi = item.get("DOI", "")
        return Work(
            source=self.name,
            work_id=doi,
            title=" ".join(item.get("title") or []),
            abstract=strip_jats(item.get("abstract", "")),
            year=parts[0][0] if parts and parts[0] else None,
            link=f"https://doi.org/{doi}" if doi else item.get("URL", ""),
            doi=doi,
            type=item.get("type", ""),
            urls=(item.get("URL", ""),) if item.get("URL") else (),
        )
