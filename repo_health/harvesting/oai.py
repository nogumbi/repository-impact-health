"""OAI-PMH harvester for the SADiLaR repository (DSpace 7)."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Protocol

from .xoai import Page, RawRecord, parse_page, parse_sets

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://repo.sadilar.org/server/oai/request"


class HttpGetter(Protocol):
    def get(self, url: str, params: dict[str, str] | None = None) -> object: ...


class OaiHarvester:
    """Pages through ListRecords with resumption tokens. Read-only GETs only."""

    def __init__(self, http: HttpGetter, base_url: str = DEFAULT_BASE_URL) -> None:
        self._http = http
        self._base_url = base_url

    def iter_records(self, include_deleted: bool = False) -> Iterator[RawRecord]:
        params: dict[str, str] = {"verb": "ListRecords", "metadataPrefix": "xoai"}
        while True:
            page = self._fetch(params)
            for record in page.records:
                if include_deleted or not record.deleted:
                    yield record
            if not page.resumption_token:
                return
            params = {"verb": "ListRecords", "resumptionToken": page.resumption_token}

    def list_sets(self) -> dict[str, str]:
        """All OAI sets (DSpace communities and collections) as setSpec -> name."""
        sets: dict[str, str] = {}
        params: dict[str, str] = {"verb": "ListSets"}
        while True:
            page = parse_sets(self._http.get(self._base_url, params=params).text)  # type: ignore[attr-defined]
            sets.update(page.sets)
            if not page.resumption_token:
                return sets
            params = {"verb": "ListSets", "resumptionToken": page.resumption_token}

    def _fetch(self, params: dict[str, str]) -> Page:
        response = self._http.get(self._base_url, params=params)
        page = parse_page(response.text)  # type: ignore[attr-defined]
        logger.info(
            "Harvested %d records (list size %s)", len(page.records), page.complete_list_size
        )
        return page
