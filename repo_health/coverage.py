"""Language coverage: resources per official language and resource type."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .languages import LANGUAGES
from .models import Record


@dataclass(frozen=True)
class Gap:
    language: str
    language_name: str
    resource_type: str
    type_label: str
    count: int
    best_language: str
    best_count: int

    @property
    def shortfall(self) -> int:
        return self.best_count - self.count


@dataclass(frozen=True)
class Coverage:
    languages: list[dict]  # code, name, total
    types: list[dict]  # name, label, total
    matrix: dict[str, dict[str, int]]  # language code -> type -> count
    gaps: list[Gap]
    no_official_language: int


def coverage(records: Sequence[Record], type_labels: Mapping[str, str], top_gaps: int = 10) -> Coverage:
    types = [t for t in type_labels if t != "other"] + ["other"]
    matrix = {lang.code: {t: 0 for t in types} for lang in LANGUAGES}
    totals = {lang.code: 0 for lang in LANGUAGES}
    for record in records:
        for code in record.languages:
            if code in matrix:
                matrix[code][record.resource_type] = matrix[code].get(record.resource_type, 0) + 1
                totals[code] += 1

    names = {lang.code: lang.name for lang in LANGUAGES}
    # For each type, rank languages from least to best covered. Listing every
    # type's worst gap first keeps one large type from filling the whole list.
    ranked: list[tuple[int, Gap]] = []
    for t in types:
        if t == "other":
            continue
        best = max(matrix, key=lambda code: matrix[code][t])
        worst_first = sorted((c for c in matrix if c != best), key=lambda c: matrix[c][t])
        for rank, code in enumerate(worst_first):
            gap = Gap(code, names[code], t, type_labels[t], matrix[code][t], best, matrix[best][t])
            ranked.append((rank, gap))
    ranked.sort(key=lambda item: (item[0], -item[1].shortfall))
    gaps = [gap for _, gap in ranked if gap.shortfall > 0]

    return Coverage(
        languages=[{"code": l.code, "name": l.name, "total": totals[l.code]} for l in LANGUAGES],
        types=[
            {"name": t, "label": type_labels.get(t, t), "total": sum(r.resource_type == t for r in records)}
            for t in types
        ],
        matrix=matrix,
        gaps=gaps[:top_gaps],
        no_official_language=sum(not r.languages for r in records),
    )
