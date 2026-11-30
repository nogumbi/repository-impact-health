"""Turns raw OAI-PMH records into normalised ``Record`` objects."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..languages import to_code
from ..models import Record
from .xoai import REDACTED, RawRecord

# Contact names are personal data; only their presence is needed for the rules.
EXTRA_REDACTED_FIELDS = {"dc.contact.name"}

_HANDLE_RE = re.compile(r"(\d+(?:\.\d+)*/\d+)\s*$")


@dataclass(frozen=True, slots=True)
class TypeRule:
    name: str
    label: str
    when: tuple[Mapping[str, tuple[str, ...]], ...]


class TypeClassifier:
    """Groups records into resource types using rules from a TOML file."""

    def __init__(self, rules: Sequence[TypeRule]) -> None:
        self.rules = list(rules)

    @classmethod
    def from_file(cls, path: Path) -> "TypeClassifier":
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        return cls(
            [
                TypeRule(
                    name=t["name"],
                    label=t.get("label", t["name"]),
                    when=tuple(
                        {field: tuple(w.lower() for w in words) for field, words in clause.items()}
                        for clause in t["when"]
                    ),
                )
                for t in data["types"]
            ]
        )

    def labels(self) -> dict[str, str]:
        return {r.name: r.label for r in self.rules} | {"other": "Other"}

    def classify(self, fields: Mapping[str, list[str]]) -> str:
        for rule in self.rules:
            if any(self._clause_matches(clause, fields) for clause in rule.when):
                return rule.name
        return "other"

    @staticmethod
    def _clause_matches(clause: Mapping[str, tuple[str, ...]], fields: Mapping[str, list[str]]) -> bool:
        return all(
            any(word in value.lower() for value in fields.get(field, []) for word in words)
            for field, words in clause.items()
        )


def normalise(raw: RawRecord, classifier: TypeClassifier) -> Record:
    fields = {k: list(v) for k, v in raw.fields.items()}
    for key in EXTRA_REDACTED_FIELDS & fields.keys():
        fields[key] = [REDACTED for _ in fields[key]]

    def first(*keys: str) -> str:
        for key in keys:
            if fields.get(key):
                return fields[key][0]
        return ""

    handle = raw.handle or _handle_from_uri(first("dc.identifier.uri"))
    languages: list[str] = []
    for value in fields.get("dc.language.iso", []) + fields.get("dc.languages", []):
        code = to_code(value)
        if code and code not in languages:
            languages.append(code)

    return Record(
        handle=handle,
        title=first("dc.title"),
        description=first("dc.description", "dc.description.abstract"),
        url=first("dc.identifier.uri") or f"https://hdl.handle.net/{handle}",
        date_issued=first("dc.date.issued"),
        languages=languages,
        resource_type=classifier.classify(fields),
        licence=first("dc.rights.license", "dc.rights", "dc.rights.uri"),
        doi=first("dc.identifier.doi"),
        islrn=first("dc.identifier.islrn"),
        downloadable_files=raw.original_files,
        access_status=raw.access_status,
        fields=fields,
    )


def _handle_from_uri(uri: str) -> str:
    match = _HANDLE_RE.search(uri)
    return match.group(1) if match else uri
