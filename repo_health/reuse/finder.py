"""Finds evidence of reuse for repository records across ReuseSources.

Two passes per source:

1. Identifier pass (sources that can search identifiers). Handles and ISLRNs
   of a group of records are ORed into one query. If works come back and the
   source searches full text, the group is split in half and each half is
   searched again, down to single records (adaptive group testing). A work
   returned for a single record's identifiers really contains one of them.
   This finds handles cited in full text with far fewer queries than one
   query per record, which matters under OpenAlex's free daily budget.

2. Title pass. Distinctive titles are searched in batches, and a work counts
   only if the exact title appears in its title or abstract, which is shown
   as the evidence.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field

from ..models import Confidence, Evidence, Record
from ..storage import Storage
from .base import QuotaExhausted, ReuseSource, Work
from .matching import (
    ReuseSettings,
    assess_title_match,
    confidence_for,
    exclusion_reason,
    identifiers,
    is_distinctive_title,
    normalise,
    visible_matches,
)

logger = logging.getLogger(__name__)

DISPLAY_NAMES = {"openalex": "OpenAlex", "crossref": "Crossref"}

FULL_TEXT_NOTE = (
    "{source} found this identifier in the work's full text. The full text is not "
    "returned by the API; open the work to see the citation."
)


@dataclass(frozen=True)
class IdUnit:
    record: Record
    kind: str
    value: str


@dataclass
class SourceReport:
    source: str
    identifier_searched: int = 0
    title_searched: int = 0
    title_eligible: int = 0
    evidence: int = 0
    complete: bool = True
    stopped_reason: str = ""
    running: bool = False  # True while a run is in progress (saved periodically)


@dataclass
class FinderReport:
    records: int
    sources: list[SourceReport] = field(default_factory=list)
    repository_mentions: list[dict] = field(default_factory=list)
    # Works that cite a community, collection or withdrawn record handle.
    other_handle_links: list[dict] = field(default_factory=list)
    mentions_done: bool = False
    other_started: bool = False


class ReuseFinder:
    def __init__(
        self,
        sources: Sequence[ReuseSource],
        storage: Storage,
        settings: ReuseSettings,
        progress: Callable[[str], None] = lambda message: None,
    ) -> None:
        self._sources = list(sources)
        self._storage = storage
        self._settings = settings
        self._progress = progress

    def run(self, records: Sequence[Record], other_handles: dict[str, dict] | None = None) -> FinderReport:
        """Search every source. ``other_handles`` maps non-resource handles
        (communities, collections, withdrawn records) to {"kind", "name"}.

        Evidence for a source is rebuilt when that source starts, and the
        report is saved after every step, so the dashboard stays current even
        while a long run waits for a rate limit to reset.
        """
        report = FinderReport(records=len(records))
        self._report = report
        for source in self._sources:
            self._storage.clear_evidence([source.name])
            source_report = SourceReport(source.name, running=True)
            report.sources.append(source_report)

            def mentions(source: ReuseSource = source) -> None:
                report.repository_mentions = self._repository_mentions(source, records)
                report.mentions_done = True

            def other(source: ReuseSource = source) -> None:
                report.other_started = True
                self._other_handle_pass(source, other_handles or {}, report.other_handle_links)

            passes: list[Callable[[], None]] = []
            if source.searches_full_text:
                passes.append(mentions)
            if source.searches_identifiers:
                passes.append(lambda source=source, sr=source_report: self._identifier_pass(source, records, sr))
            if source.searches_identifiers and other_handles:
                passes.append(other)
            passes.append(lambda source=source, sr=source_report: self._title_pass(source, records, sr))
            # Each pass is tried even after another ran out of budget, so the
            # answers already cached for later passes are always replayed.
            for run_pass in passes:
                try:
                    run_pass()
                except QuotaExhausted as exc:
                    source_report.complete = False
                    source_report.stopped_reason = str(exc)
                    logger.warning("%s stopped early: %s", source.name, exc)
                self._save_report(report)
            source_report.running = False
            self._save_report(report)
        return report

    def _checkpoint(self) -> None:
        if getattr(self, "_report", None) is not None:
            self._save_report(self._report)

    def _save_report(self, report: FinderReport) -> None:
        """Merge this run into the stored report, so sources can run separately."""
        stored = json.loads(self._storage.meta().get("reuse_report", "{}"))
        by_source = {s["source"]: s for s in stored.get("sources", [])}
        by_source.update({s.source: asdict(s) for s in report.sources})
        merged = {
            "records": report.records,
            "sources": list(by_source.values()),
            "repository_mentions": report.repository_mentions
            if report.mentions_done
            else stored.get("repository_mentions", []),
            "other_handle_links": report.other_handle_links
            if report.other_started
            else stored.get("other_handle_links", []),
        }
        self._storage.set_meta("reuse_report", json.dumps(merged))

    # Repository-wide count -------------------------------------------------

    def _repository_mentions(self, source: ReuseSource, records: Sequence[Record]) -> list[dict]:
        works = source.search([self._settings.handle_prefix])
        kept = [
            w
            for w in works
            if exclusion_reason(w, None, self._settings) is None
            # Copies of any resource in other repositories are not reuse.
            and not (w.type.lower() == "dataset" and any(exclusion_reason(w, r, self._settings) for r in records))
        ]
        self._progress(f"{source.name}: {len(kept)} works mention a repository handle")
        return [w.to_dict() for w in kept]

    # Non-resource handles -------------------------------------------------

    def _other_handle_pass(self, source: ReuseSource, other_handles: dict[str, dict], links: list[dict]) -> None:
        """Which works cite a community, collection or withdrawn record handle.

        These citations are real, but they cannot be linked to one resource.
        Links are appended to ``links`` as they are found, so a run that stops
        on a quota keeps what it learned.
        """

        def on_leaf(unit: IdUnit, works: Sequence[Work], trusted: bool) -> None:
            if not trusted:
                return
            info = other_handles[unit.value]
            for w in works:
                links.append(
                    {"work_id": w.work_id, "title": w.title, "year": w.year, "link": w.link,
                     "handle": unit.value, "kind": info.get("kind", ""), "name": info.get("name", "")}
                )

        units = [IdUnit(Record(handle=h, title=info.get("name", "")), "handle", h) for h, info in other_handles.items()]
        size = max(1, source.max_phrases_per_query)
        for i in range(0, len(units), size):
            self._probe(source, units[i : i + size], on_leaf)
        self._storage.mark_searched(source.name, "other", other_handles)
        self._progress(f"{source.name}: {len(links)} citations of collection, community or withdrawn handles")

    # Identifier pass -------------------------------------------------------

    def _identifier_pass(self, source: ReuseSource, records: Sequence[Record], report: SourceReport) -> None:
        # Group testing runs over (record, identifier) units, so a single unit
        # that still returns works is attributed without any further query.
        units = [IdUnit(r, kind, value) for r in records for kind, value in identifiers(r)]
        size = max(1, source.max_phrases_per_query)
        groups = [units[i : i + size] for i in range(0, len(units), size)]
        for number, group in enumerate(groups, 1):
            self._probe(source, group, lambda unit, works, trusted: self._attribute(source, unit, works, report, trusted))
            handles = list(dict.fromkeys(u.record.handle for u in group))
            self._storage.mark_searched(source.name, "identifier", handles)
            report.identifier_searched = len(
                self._storage.searched().get((source.name, "identifier"), set())
            )
            self._checkpoint()
            self._progress(f"{source.name}: identifier group {number}/{len(groups)} done")

    def _probe(
        self,
        source: ReuseSource,
        group: Sequence["IdUnit"],
        on_leaf: Callable[["IdUnit", Sequence[Work], bool], None],
    ) -> None:
        """Adaptive group testing. ``on_leaf(unit, works, trusted)`` receives the
        works for each unit; ``trusted`` is True when the unit was queried alone,
        so every returned work really contains its identifier."""
        works = [
            w
            for w in source.search([u.value for u in group])
            # Drop excluded works and copies of any record in the group first,
            # so they do not cause needless splitting.
            if all(exclusion_reason(w, u.record, self._settings) is None for u in group)
        ]
        if not works:
            return
        if len(group) == 1 or not source.searches_full_text:
            for unit in group:
                on_leaf(unit, works, len(group) == 1)
            return
        middle = len(group) // 2
        self._probe(source, group[:middle], on_leaf)
        self._probe(source, group[middle:], on_leaf)

    def _attribute(
        self, source: ReuseSource, unit: "IdUnit", works: Sequence[Work], report: SourceReport, trust_full_text: bool
    ) -> None:
        evidence = []
        for work in works:
            if exclusion_reason(work, unit.record, self._settings):
                continue
            visible = [
                m for m in visible_matches(work, unit.record, self._settings, titles=False)
                if m.matched_text == unit.value
            ]
            if visible:
                m = visible[0]
                where = f"{m.found_in}: {m.snippet}"
            elif trust_full_text and source.searches_full_text:
                where = FULL_TEXT_NOTE.format(source=DISPLAY_NAMES.get(source.name, source.name))
            else:
                continue
            evidence.append(self._evidence(unit.record, work, unit.kind, unit.value, where))
        self._save(evidence, report)

    # Title pass --------------------------------------------------------------

    def _title_pass(self, source: ReuseSource, records: Sequence[Record], report: SourceReport) -> None:
        by_title: dict[str, list[Record]] = defaultdict(list)
        for record in records:
            if is_distinctive_title(record.title, self._settings):
                by_title[normalise(record.title)].append(record)
        report.title_eligible = sum(len(rs) for rs in by_title.values())
        keys = list(by_title)
        size = source.max_phrases_per_query
        batches = [keys[i : i + size] for i in range(0, len(keys), size)]
        for number, batch in enumerate(batches, 1):
            phrases = [by_title[k][0].title for k in batch]
            works = source.search(phrases)
            evidence = []
            for key in batch:
                for record in by_title[key]:
                    for work in works:
                        if exclusion_reason(work, record, self._settings):
                            continue
                        for m in visible_matches(work, record, self._settings):
                            if m.matched_on == "title":
                                confidence, note = assess_title_match(work, record, self._settings)
                                evidence.append(
                                    self._evidence(
                                        record, work, "title", m.matched_text, f"{m.found_in}: {m.snippet}",
                                        confidence=confidence, note=note,
                                    )
                                )
            self._save(evidence, report)
            handles = [r.handle for k in batch for r in by_title[k]]
            self._storage.mark_searched(source.name, "title", handles)
            report.title_searched += len(handles)
            if number % 10 == 0 or number == len(batches):
                self._progress(f"{source.name}: title batch {number}/{len(batches)} done")

    # Helpers -----------------------------------------------------------------

    def _evidence(
        self,
        record: Record,
        work: Work,
        kind: str,
        value: str,
        where: str,
        confidence: Confidence | None = None,
        note: str = "",
    ) -> Evidence:
        return Evidence(
            handle=record.handle,
            source=work.source,
            work_id=work.work_id,
            work_title=work.title,
            year=work.year,
            link=work.link,
            confidence=confidence or confidence_for(kind),
            matched_on=kind,
            matched_text=value,
            snippet=where,
            note=note,
        )

    def _save(self, evidence: list[Evidence], report: SourceReport) -> None:
        if evidence:
            # Attribute evidence to the source that found it.
            evidence = [e.model_copy(update={"source": report.source}) for e in evidence]
            self._storage.add_evidence(evidence)
            report.evidence += len(evidence)
