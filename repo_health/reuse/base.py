"""The ReuseSource interface.

A source only knows how to ask one bibliographic database for works that
contain some exact phrases. All matching and attribution logic lives in
``matching.py`` and ``finder.py``, so a new source (for example Semantic
Scholar or DataCite) is a new class with one method, and nothing else changes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class Work:
    """A publication returned by a source, with the text we can show as evidence."""

    source: str
    work_id: str
    title: str
    abstract: str = ""
    year: int | None = None
    link: str = ""
    doi: str = ""
    type: str = ""
    urls: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Work":
        return cls(**{**data, "urls": tuple(data.get("urls", ()))})


class QuotaExhausted(Exception):
    """The source's rate limit or our own request budget is used up for now."""


class ReuseSource(ABC):
    name: str
    # How many phrases one query may OR together.
    max_phrases_per_query: int = 1
    # True when the source may match text it does not return (for example full
    # text), so a hit cannot always be attributed by reading the result.
    searches_full_text: bool = False
    # True when exact identifier strings (handles, ISLRNs) can be searched.
    searches_identifiers: bool = False

    @abstractmethod
    def search(self, phrases: Sequence[str]) -> list[Work]:
        """Return works containing any of the exact phrases."""
