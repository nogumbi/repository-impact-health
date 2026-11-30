"""Builds the dashboard's reports from storage, rules and settings.

The API layer only calls these functions and serialises the result.
"""

from __future__ import annotations

import csv
import re
import io
import json
from collections import defaultdict
from collections.abc import Sequence

from .coverage import coverage
from .harvesting.normalise import TypeClassifier
from .languages import BY_CODE
from .models import Confidence, Evidence, Record, RecordHealth, Severity
from .rules import RuleSet, RulesEngine, summarise
from .storage import Storage


class ReportService:
    def __init__(self, storage: Storage, engine: RulesEngine, rules: RuleSet, classifier: TypeClassifier) -> None:
        self._storage = storage
        self._engine = engine
        self._rules = rules
        self._classifier = classifier

    # Status ----------------------------------------------------------------

    def status(self) -> dict:
        meta = self._storage.meta()
        reuse = json.loads(meta.get("reuse_report", "{}"))
        return {
            "records": len(self._storage.records()),
            "records_source": meta.get("records_source", "none"),
            "harvested_at": meta.get("harvested_at"),
            "reuse_sources": reuse.get("sources", []),
        }

    # Reuse -------------------------------------------------------------------

    def reuse(self) -> dict:
        records = self._storage.records()
        evidence = self._storage.evidence()
        counted = [e for e in evidence if e.confidence in COUNTED]
        by_handle: dict[str, list[Evidence]] = defaultdict(list)
        for e in evidence:
            by_handle[e.handle].append(e)
        lookup = {r.handle: r for r in records}
        labels = self._classifier.labels()

        resources = [
            self._resource_reuse(lookup[h], items, labels) for h, items in by_handle.items() if h in lookup
        ]
        resources.sort(key=lambda r: (-r["high_works"], -r["works"], -r["low_works"], r["title"]))
        reused = [r for r in resources if r["works"] > 0]
        meta = json.loads(self._storage.meta().get("reuse_report", "{}"))
        mentions = meta.get("repository_mentions", [])
        sources = meta.get("sources", [])
        n = len(records)
        unlinked = self._unlinked(mentions, counted, meta.get("other_handle_links", []), sources, n)
        prefix = re.compile(r"20\.500\.12185/\d+")
        visible = sum(bool(prefix.search(f"{w.get('title') or ''} {w.get('abstract') or ''}")) for w in mentions)
        summary = {
            "total_resources": n,
            "resources_with_evidence": len(reused),
            "percent_with_evidence": _pct(len(reused), n),
            "resources_with_high_confidence": sum(r["high_works"] > 0 for r in reused),
            "distinct_works": len({e.work_id for e in counted}),
            "evidence_items": len(counted),
            "low_confidence_matches": sum(e.confidence == Confidence.LOW for e in evidence),
            "search_complete": bool(sources) and all(s.get("complete") and not s.get("running") for s in sources),
            "repository_mentions": {
                "count": len(mentions),
                "in_title_or_abstract": visible,
                "works": sorted(
                    ({"title": w["title"], "year": w.get("year"), "link": w.get("link", "")} for w in mentions),
                    key=lambda w: -(w["year"] or 0),
                ),
            },
            "unlinked": unlinked,
            "sources": sources,
            "top": reused[:10],
            "resources": resources,
        }
        summary["key_findings"] = key_findings(summary)
        return summary

    @staticmethod
    def _unlinked(mentions: list[dict], counted: list[Evidence], other_links: list[dict],
                  sources: list[dict], total: int) -> dict:
        """Works that contain a repository handle but are linked to no resource, and why."""
        linked = {e.work_id for e in counted}
        by_work: dict[str, list[dict]] = defaultdict(list)
        for link in other_links:
            by_work[link["work_id"]].append(link)
        openalex = next((s for s in sources if s.get("source") == "openalex"), {})
        search_done = (
            openalex.get("identifier_searched", 0) >= total
            and openalex.get("complete", False)
            and not openalex.get("running", False)
        )

        reasons: dict[str, list[dict]] = defaultdict(list)
        for w in mentions:
            if w["work_id"] in linked:
                continue
            kinds = {link["kind"] for link in by_work.get(w["work_id"], [])}
            if "collection" in kinds or "community" in kinds:
                reason = "collection"
            elif "withdrawn" in kinds:
                reason = "withdrawn"
            elif not search_done:
                reason = "not_yet_checked"
            else:
                reason = "no_public_record"
            names = sorted({f"{l['name']} ({l['handle']})" for l in by_work.get(w["work_id"], [])})
            reasons[reason].append(
                {"title": w["title"], "year": w.get("year"), "link": w.get("link", ""), "cites": names}
            )
        unlinked_count = sum(len(v) for v in reasons.values())
        return {
            "count": unlinked_count,
            "percent_of_mentions": _pct(unlinked_count, len(mentions)),
            "linked_count": len(mentions) - unlinked_count,
            "reasons": [
                {"reason": key, "label": UNLINKED_LABELS[key], "count": len(reasons[key]),
                 "works": sorted(reasons[key], key=lambda w: -(w["year"] or 0))}
                for key in UNLINKED_LABELS
                if reasons.get(key)
            ],
        }

    def reuse_for(self, handle: str) -> dict | None:
        record = next((r for r in self._storage.records() if r.handle == handle), None)
        if record is None:
            return None
        works: dict[str, dict] = {}
        for e in sorted(self._storage.evidence(handle), key=lambda e: CONFIDENCE_ORDER[e.confidence]):
            work = works.setdefault(
                e.work_id,
                {"work_id": e.work_id, "title": e.work_title, "year": e.year, "link": e.link,
                 "confidence": e.confidence, "matches": []},
            )
            work["matches"].append(
                {"source": e.source, "matched_on": e.matched_on, "matched_text": e.matched_text,
                 "evidence": e.snippet, "note": e.note}
            )
        return {
            "handle": record.handle,
            "title": record.title,
            "url": record.url,
            "works": sorted(works.values(), key=lambda w: (CONFIDENCE_ORDER[w["confidence"]], -(w["year"] or 0))),
        }

    def _resource_reuse(self, record: Record, items: Sequence[Evidence], labels: dict[str, str]) -> dict:
        best: dict[str, Confidence] = {}
        for e in items:
            if e.work_id not in best or CONFIDENCE_ORDER[e.confidence] < CONFIDENCE_ORDER[best[e.work_id]]:
                best[e.work_id] = e.confidence
        level = list(best.values())
        return {
            "handle": record.handle,
            "title": record.title,
            "url": record.url,
            "resource_type": labels.get(record.resource_type, record.resource_type),
            "languages": [BY_CODE[c].name for c in record.languages if c in BY_CODE],
            "works": sum(c in COUNTED for c in level),
            "high_works": level.count(Confidence.HIGH),
            "medium_works": level.count(Confidence.MEDIUM),
            "low_works": level.count(Confidence.LOW),
        }

    # Metadata health ---------------------------------------------------------

    def _healths(self) -> tuple[list[Record], list[RecordHealth]]:
        records = self._storage.records()
        return records, self._engine.evaluate_all(records)

    def metadata_health(self) -> dict:
        records, healths = self._healths()
        summary = summarise(healths, self._rules)
        return {
            "records": summary.records,
            "average_score": summary.average_score,
            "mandatory_complete": summary.mandatory_complete,
            "mandatory_complete_percent": summary.mandatory_complete_percent,
            "score_bands": summary.score_bands,
            "failures": [
                {"rule_id": f.rule_id, "label": f.label, "severity": f.severity, "fix": f.fix,
                 "count": f.count, "percent": f.percent}
                for f in summary.failures
            ],
            "records_list": [
                {"handle": h.handle, "title": h.title, "url": r.url, "score": h.score,
                 "missing": [o.label for o in h.failures]}
                for r, h in sorted(zip(records, healths), key=lambda p: (p[1].score, p[1].title))
            ],
        }

    def fix_list_csv(self) -> str:
        records, healths = self._healths()
        fixes = {r.id: r.fix for r in self._rules.rules}
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["handle", "url", "title", "score", "severity", "rule", "problem", "how_to_fix"])
        rows = []
        for record, health in zip(records, healths):
            for o in health.failures:
                rows.append(
                    (health.score, o.severity != Severity.MANDATORY,
                     [record.handle, record.url, record.title, health.score, o.severity.value, o.label, o.message, fixes[o.rule_id]])
                )
        for _, _, row in sorted(rows, key=lambda r: (r[0], r[1], r[2][0])):
            writer.writerow(row)
        return buffer.getvalue()

    def rules(self) -> list[dict]:
        return [
            {"id": r.id, "label": r.label, "severity": r.severity, "check": r.check, "fix": r.fix,
             "fields": r.params.get("fields", [])}
            for r in self._rules.rules
        ]

    # Coverage ----------------------------------------------------------------

    def coverage(self) -> dict:
        cov = coverage(self._storage.records(), self._classifier.labels())
        return {
            "languages": cov.languages,
            "types": cov.types,
            "matrix": cov.matrix,
            "no_official_language": cov.no_official_language,
            "gaps": [
                {"language": g.language_name, "resource_type": g.type_label, "count": g.count,
                 "best_language": BY_CODE[g.best_language].name, "best_count": g.best_count,
                 "shortfall": g.shortfall}
                for g in cov.gaps
            ],
        }


COUNTED = {Confidence.HIGH, Confidence.MEDIUM}
CONFIDENCE_ORDER = {Confidence.HIGH: 0, Confidence.MEDIUM: 1, Confidence.LOW: 2}

UNLINKED_LABELS = {
    "collection": "Cites a collection or community handle, not a single resource",
    "withdrawn": "Cites the handle of a withdrawn or deleted record",
    "not_yet_checked": "Not linked yet: the identifier search has not finished",
    "no_public_record": "Contains the repository prefix, but no handle of a public record could be matched",
}


def _plural(n: int, word: str, plural: str | None = None) -> str:
    return f"{n} {word if n == 1 else (plural or word + 's')}"


def key_findings(s: dict) -> list[str]:
    """Two or three plain sentences from the final numbers."""
    mentions, unlinked = s["repository_mentions"]["count"], s["unlinked"]
    findings = []
    if mentions:
        findings.append(
            f"{_plural(mentions, 'publication')} found in OpenAlex cite or mention a SADiLaR repository handle; "
            + (
                "every one of them does so in the body of the work, not in the title or abstract, so a title or "
                "keyword search would miss them all."
                if s["repository_mentions"]["in_title_or_abstract"] == 0
                else f"{mentions - s['repository_mentions']['in_title_or_abstract']} do so only in the body of the work."
            )
        )
        traced = mentions - unlinked["count"]
        sentence = (
            f"{traced} of them can be traced to a specific resource; {unlinked['count']} "
            f"({unlinked['percent_of_mentions']}%) cannot"
        )
        reasons = {r["reason"]: r["count"] for r in unlinked["reasons"]}
        parts = []
        if reasons.get("collection"):
            parts.append(f"{reasons['collection']} cite a whole collection rather than one resource")
        if reasons.get("withdrawn"):
            parts.append(f"{reasons['withdrawn']} cite a withdrawn record")
        if reasons.get("not_yet_checked"):
            parts.append(f"{reasons['not_yet_checked']} are waiting for the identifier search to finish")
        if reasons.get("no_public_record"):
            parts.append(f"{reasons['no_public_record']} contain the repository prefix without a matchable handle")
        findings.append(sentence + (": " + ", ".join(parts) if parts else "") + ".")
    findings.append(
        f"{_plural(s['resources_with_evidence'], 'resource')} ({s['percent_with_evidence']}% of "
        f"{s['total_resources']}) have published evidence of reuse, "
        + (
            "all of them cited by handle or ISLRN."
            if s["resources_with_high_confidence"] == s["resources_with_evidence"]
            else f"{s['resources_with_high_confidence']} of them cited by handle or ISLRN."
        )
        + ("" if s["search_complete"] else " The search is still running.")
    )
    findings.append(LOWER_BOUND_NOTE)
    return findings


LOWER_BOUND_NOTE = "OpenAlex full-text coverage is incomplete, so these are lower bounds."


def _pct(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0
