"""Domain models shared by every module."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class Record(BaseModel):
    """One repository item, normalised from its OAI-PMH metadata.

    ``fields`` keeps every metadata value keyed by DSpace field name (for
    example ``dc.rights.license``) so the rules engine can check any field.
    Values of personal contact fields (emails) are redacted at harvest time.
    """

    handle: str
    title: str = ""
    description: str = ""
    url: str = ""
    date_issued: str = ""
    languages: list[str] = Field(default_factory=list, description="ISO 639-1 style codes")
    resource_type: str = "other"
    licence: str = ""
    doi: str = ""
    islrn: str = ""
    downloadable_files: int = 0
    access_status: str = ""
    fields: dict[str, list[str]] = Field(default_factory=dict)


class Severity(StrEnum):
    MANDATORY = "mandatory"
    RECOMMENDED = "recommended"


class RuleOutcome(BaseModel):
    rule_id: str
    label: str
    severity: Severity
    passed: bool
    message: str = ""


class RecordHealth(BaseModel):
    handle: str
    title: str
    score: float = Field(description="0 to 100, weighted by rule weight")
    outcomes: list[RuleOutcome]

    @property
    def failures(self) -> list[RuleOutcome]:
        return [o for o in self.outcomes if not o.passed]


class Confidence(StrEnum):
    HIGH = "high"  # the work contains the resource's handle, DOI or ISLRN
    MEDIUM = "medium"  # the work mentions the exact, specific resource title
    # Shown for transparency but NOT counted as reuse: a title match that may be
    # a coincidence, or a publication that describes the resource itself.
    LOW = "low"


class Evidence(BaseModel):
    """A work that cites or mentions a resource, with the proof of the match."""

    handle: str
    source: str
    work_id: str
    work_title: str
    year: int | None = None
    link: str = ""
    confidence: Confidence
    matched_on: str = Field(description="What matched: 'handle', 'doi', 'islrn' or 'title'")
    matched_text: str = Field(description="The identifier or title that was found")
    snippet: str = Field(default="", description="Where in the work the match was found")
    note: str = Field(default="", description="Why the confidence was lowered, if it was")
