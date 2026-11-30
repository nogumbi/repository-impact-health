"""Check types used by metadata rules.

Open/closed: each check is a function registered under a name. A new check
type is a new decorated function; the engine and existing checks stay as they
are, and rules in the TOML file can use it straight away.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..models import Record


@dataclass(frozen=True, slots=True)
class CheckResult:
    passed: bool
    message: str = ""


CheckFn = Callable[[Record, dict[str, Any]], CheckResult]
CHECKS: dict[str, CheckFn] = {}


def check(name: str) -> Callable[[CheckFn], CheckFn]:
    def register(fn: CheckFn) -> CheckFn:
        if name in CHECKS:
            raise ValueError(f"Check '{name}' is already registered.")
        CHECKS[name] = fn
        return fn

    return register


def _values(record: Record, fields: list[str]) -> list[str]:
    return [v for f in fields for v in record.fields.get(f, []) if v.strip()]


def _missing(fields: list[str]) -> str:
    return f"Missing: {', '.join(fields)}"


@check("present")
def present(record: Record, params: dict[str, Any]) -> CheckResult:
    fields = params["fields"]
    if _values(record, fields):
        return CheckResult(True)
    return CheckResult(False, _missing(fields))


@check("min_length")
def min_length(record: Record, params: dict[str, Any]) -> CheckResult:
    fields, minimum = params["fields"], int(params["min_length"])
    values = _values(record, fields)
    if not values:
        return CheckResult(False, _missing(fields))
    longest = max(len(v) for v in values)
    if longest < minimum:
        return CheckResult(False, f"Too short: {longest} characters (minimum {minimum})")
    return CheckResult(True)


@check("pattern")
def pattern(record: Record, params: dict[str, Any]) -> CheckResult:
    fields, regex = params["fields"], re.compile(params["pattern"])
    values = _values(record, fields)
    if not values:
        return CheckResult(False, _missing(fields))
    bad = [v for v in values if not regex.fullmatch(v.strip())]
    if bad:
        return CheckResult(False, f"Invalid value: {', '.join(repr(v) for v in bad[:3])}")
    return CheckResult(True)


@check("downloadable")
def downloadable(record: Record, params: dict[str, Any]) -> CheckResult:
    if record.downloadable_files > 0:
        return CheckResult(True)
    if _values(record, params.get("external_link_fields", [])):
        return CheckResult(True, "No files in the repository, but an external link is given")
    return CheckResult(False, "No downloadable file and no external link")
