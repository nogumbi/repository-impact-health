"""Matching and confidence logic. Pure functions, no network.

Rules:
* An exact identifier (handle, DOI or ISLRN) found in a work is HIGH confidence.
* The exact, distinctive resource title found in a work's title or abstract is
  MEDIUM confidence.
* Nothing is recorded without the matched text and where it was found.
* Copies of the resource in other repositories, the repository's own pages and
  configured exclusions are not evidence of reuse.
"""

from __future__ import annotations

import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from ..languages import LANGUAGES
from ..models import Confidence, Record
from .base import Work

IDENTIFIER_KINDS = ("handle", "doi", "islrn")


def normalise(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", plain).split())


def contains_phrase(text: str, phrase: str) -> bool:
    """Whole-word, case and punctuation insensitive phrase match."""
    needle = normalise(phrase)
    return bool(needle) and f" {needle} " in f" {normalise(text)} "


def snippet(text: str, phrase: str, width: int = 70) -> str:
    """The part of ``text`` around ``phrase``, for showing evidence."""
    words = [re.escape(w) for w in normalise(phrase).split()]
    pattern = r"[\W_]+".join(words)
    match = re.search(pattern, unicodedata.normalize("NFKD", text), flags=re.IGNORECASE)
    if not match:
        return text[: 2 * width]
    start, end = max(0, match.start() - width), min(len(text), match.end() + width)
    return ("..." if start else "") + text[start:end].strip() + ("..." if end < len(text) else "")


@dataclass(frozen=True)
class ReuseSettings:
    handle_prefix: str = "20.500.12185"
    own_hosts: tuple[str, ...] = ("repo.sadilar.org",)
    min_words: int = 3
    min_characters: int = 12
    generic_words: frozenset[str] = field(default_factory=frozenset)
    excluded_works: dict[str, str] = field(default_factory=dict)
    mirror_title_similarity: float = 0.85
    min_specific_words: int = 2
    describing_title_similarity: float = 0.85

    @classmethod
    def from_file(cls, path: Path) -> "ReuseSettings":
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        repo, titles, exclude = data.get("repository", {}), data.get("titles", {}), data.get("exclude", {})
        return cls(
            handle_prefix=repo.get("handle_prefix", cls.handle_prefix),
            own_hosts=tuple(repo.get("own_hosts", cls.own_hosts)),
            min_words=titles.get("min_words", cls.min_words),
            min_characters=titles.get("min_characters", cls.min_characters),
            generic_words=frozenset(normalise(w) for w in titles.get("generic_words", [])),
            excluded_works={_id_key(w["id"]): w.get("reason", "") for w in exclude.get("works", [])},
            mirror_title_similarity=exclude.get("mirror_title_similarity", cls.mirror_title_similarity),
            min_specific_words=titles.get("min_specific_words", cls.min_specific_words),
            describing_title_similarity=titles.get(
                "describing_title_similarity", cls.describing_title_similarity
            ),
        )


_LANGUAGE_WORDS = frozenset(
    w for lang in LANGUAGES for name in (lang.name, *lang.aliases) for w in normalise(name).split()
)


def is_distinctive_title(title: str, settings: ReuseSettings) -> bool:
    words = normalise(title).split()
    if len(words) < settings.min_words or len(title.strip()) < settings.min_characters:
        return False
    return any(w not in settings.generic_words and w not in _LANGUAGE_WORDS for w in words)


def identifiers(record: Record) -> list[tuple[str, str]]:
    """(kind, value) pairs that uniquely identify a record."""
    found = [("handle", record.handle)]
    if record.doi:
        found.append(("doi", record.doi.removeprefix("https://doi.org/")))
    if record.islrn:
        found.append(("islrn", record.islrn))
    return [(kind, value) for kind, value in found if value]


def specific_words(title: str, settings: ReuseSettings) -> list[str]:
    """Words of a title that are neither generic nor language names."""
    return [w for w in normalise(title).split() if w not in settings.generic_words and w not in _LANGUAGE_WORDS]


def has_acronym(title: str) -> bool:
    """A token with two or more capitals (NCHLT, SADE, SAMuLCAT), not a generic one."""
    return any(
        sum(ch.isupper() for ch in token) >= 2
        and token.strip("()").upper() not in GENERIC_ACRONYMS
        and normalise(token) not in _LANGUAGE_WORDS  # "IsiNdebele" is a language, not an acronym
        for token in re.split(r"[\s/-]+", title)
    )


GENERIC_ACRONYMS = {"TTS", "ASR", "POS", "NER", "NLP", "HLT", "CC", "BY", "II", "III", "IV"}


def assess_title_match(work: Work, record: Record, settings: ReuseSettings) -> tuple[Confidence, str]:
    """Confidence for a work that contains a resource's exact title.

    MEDIUM unless one of two rules lowers it to LOW (shown, never counted):
    1. Descriptive title: fewer than ``min_specific_words`` specific words and
       no acronym, so the phrase can occur in a paper by coincidence.
    2. Describing paper: the work's own title is (nearly) the resource title,
       so it is the publication that introduces the resource, not a reuse.
    """
    similarity = SequenceMatcher(None, normalise(work.title), normalise(record.title)).ratio()
    if similarity >= settings.describing_title_similarity or normalise(work.title).endswith(normalise(record.title)):
        return Confidence.LOW, (
            "The work's title is essentially the resource title, so it is most likely the publication that "
            "describes the resource. It is not counted as reuse."
        )
    words = specific_words(record.title, settings)
    if len(words) < settings.min_specific_words and not has_acronym(record.title):
        found = ", ".join(f'"{w}"' for w in words) or "none"
        return Confidence.LOW, (
            f"Descriptive title with only {len(words)} specific word(s) ({found}), so the phrase could appear "
            "by coincidence. It is not counted as reuse."
        )
    return Confidence.MEDIUM, ""


def confidence_for(matched_on: str) -> Confidence:
    return Confidence.HIGH if matched_on in IDENTIFIER_KINDS else Confidence.MEDIUM


@dataclass(frozen=True)
class Match:
    matched_on: str
    matched_text: str
    found_in: str
    snippet: str

    @property
    def confidence(self) -> Confidence:
        return confidence_for(self.matched_on)


def visible_matches(work: Work, record: Record, settings: ReuseSettings, titles: bool = True) -> list[Match]:
    """Matches of the record's identifiers or title in the text the work shows."""
    matches = []
    for place, text in (("title", work.title), ("abstract", work.abstract)):
        if not text:
            continue
        for kind, value in identifiers(record):
            if contains_phrase(text, value):
                matches.append(Match(kind, value, place, snippet(text, value)))
        if titles and is_distinctive_title(record.title, settings) and contains_phrase(text, record.title):
            matches.append(Match("title", record.title, place, snippet(text, record.title)))
    # Keep the strongest match per kind.
    best: dict[str, Match] = {}
    for m in matches:
        best.setdefault(m.matched_on, m)
    return list(best.values())


def _id_key(value: str) -> str:
    value = value.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:", "https://openalex.org/"):
        value = value.removeprefix(prefix)
    return value


def exclusion_reason(work: Work, record: Record | None, settings: ReuseSettings) -> str | None:
    """Why a work is not evidence of reuse, or None if it may be."""
    for key in (_id_key(work.work_id), _id_key(work.doi)):
        if key and key in settings.excluded_works:
            return settings.excluded_works[key] or "Excluded in reuse.toml"
    if any(host in url for url in (work.link, *work.urls) for host in settings.own_hosts if url):
        return "The repository's own record"
    if record is not None and work.type.lower() == "dataset":
        similarity = SequenceMatcher(None, normalise(work.title), normalise(record.title)).ratio()
        if similarity >= settings.mirror_title_similarity:
            return "A copy of the resource in another repository"
    return None
