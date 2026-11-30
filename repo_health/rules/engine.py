"""Loads metadata rules from TOML and scores records against them."""

from __future__ import annotations

import tomllib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..models import Record, RecordHealth, RuleOutcome, Severity
from .checks import CHECKS


class RulesError(ValueError):
    """The rules file is invalid. The message says which rule and why."""


@dataclass(frozen=True)
class Rule:
    id: str
    label: str
    severity: Severity
    check: str
    fix: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RuleSet:
    rules: tuple[Rule, ...]
    weights: dict[Severity, float]

    @classmethod
    def from_file(cls, path: Path) -> "RuleSet":
        return cls.from_dict(tomllib.loads(path.read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RuleSet":
        scoring = data.get("scoring", {})
        weights = {
            Severity.MANDATORY: float(scoring.get("mandatory_weight", 2)),
            Severity.RECOMMENDED: float(scoring.get("recommended_weight", 1)),
        }
        rules, seen = [], set()
        for raw in data.get("rules", []):
            rule_id = raw.get("id", "?")
            if rule_id in seen:
                raise RulesError(f"Duplicate rule id '{rule_id}'.")
            seen.add(rule_id)
            if raw.get("check") not in CHECKS:
                raise RulesError(
                    f"Rule '{rule_id}' uses unknown check '{raw.get('check')}'. "
                    f"Known checks: {', '.join(sorted(CHECKS))}."
                )
            try:
                severity = Severity(raw.get("severity", "mandatory"))
            except ValueError:
                raise RulesError(f"Rule '{rule_id}' has an unknown severity.") from None
            params = {
                k: v for k, v in raw.items() if k not in {"id", "label", "severity", "check", "fix"}
            }
            rules.append(
                Rule(rule_id, raw.get("label", rule_id), severity, raw["check"], raw.get("fix", ""), params)
            )
        if not rules:
            raise RulesError("The rules file defines no rules.")
        return cls(tuple(rules), weights)


class RulesEngine:
    def __init__(self, rules: RuleSet) -> None:
        self.rules = rules

    def evaluate(self, record: Record) -> RecordHealth:
        outcomes = []
        for rule in self.rules.rules:
            result = CHECKS[rule.check](record, rule.params)
            outcomes.append(
                RuleOutcome(
                    rule_id=rule.id,
                    label=rule.label,
                    severity=rule.severity,
                    passed=result.passed,
                    message=result.message,
                )
            )
        total = sum(self.rules.weights[o.severity] for o in outcomes)
        earned = sum(self.rules.weights[o.severity] for o in outcomes if o.passed)
        score = round(100 * earned / total, 1) if total else 100.0
        return RecordHealth(handle=record.handle, title=record.title, score=score, outcomes=outcomes)

    def evaluate_all(self, records: Sequence[Record]) -> list[RecordHealth]:
        return [self.evaluate(r) for r in records]


@dataclass(frozen=True)
class RuleFailure:
    rule_id: str
    label: str
    severity: Severity
    fix: str
    count: int
    percent: float


@dataclass(frozen=True)
class HealthSummary:
    records: int
    average_score: float
    mandatory_complete: int
    mandatory_complete_percent: float
    failures: list[RuleFailure]
    score_bands: dict[str, int]


SCORE_BANDS = (("90 to 100", 90), ("75 to 89", 75), ("50 to 74", 50), ("below 50", 0))


def summarise(healths: Sequence[RecordHealth], rules: RuleSet) -> HealthSummary:
    n = len(healths)
    failures = Counter(o.rule_id for h in healths for o in h.failures)
    complete = sum(
        all(o.passed for o in h.outcomes if o.severity == Severity.MANDATORY) for h in healths
    )
    bands = {label: 0 for label, _ in SCORE_BANDS}
    for h in healths:
        label = next(label for label, floor in SCORE_BANDS if h.score >= floor)
        bands[label] += 1
    return HealthSummary(
        records=n,
        average_score=round(sum(h.score for h in healths) / n, 1) if n else 0.0,
        mandatory_complete=complete,
        mandatory_complete_percent=_pct(complete, n),
        failures=sorted(
            (
                RuleFailure(r.id, r.label, r.severity, r.fix, failures[r.id], _pct(failures[r.id], n))
                for r in rules.rules
                if failures[r.id]
            ),
            key=lambda f: -f.count,
        ),
        score_bands=bands,
    )


def _pct(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0
