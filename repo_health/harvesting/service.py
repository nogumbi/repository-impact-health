"""Harvest records into storage, falling back to a saved sample offline."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

import httpx

from ..models import Record
from ..storage import Storage
from .normalise import TypeClassifier, normalise
from .oai import OaiHarvester
from .xoai import OaiError, RawRecord, set_handle

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HarvestResult:
    count: int
    source: str  # "live" or "sample"
    error: str = ""


def load_sample(path: Path) -> list[Record]:
    return [Record.model_validate(item) for item in json.loads(path.read_text(encoding="utf-8"))]


def harvest(
    harvester: OaiHarvester,
    classifier: TypeClassifier,
    storage: Storage,
    sample_file: Path,
    use_sample: bool = False,
) -> HarvestResult:
    if not use_sample:
        try:
            raws = list(harvester.iter_records(include_deleted=True))
            records = [normalise(raw, classifier) for raw in raws if not raw.deleted]
            if records:
                storage.set_meta("other_handles", json.dumps(other_handles(harvester, raws)))
                return HarvestResult(storage.replace_records(records, "live"), "live")
            error = "The repository returned no records."
        except (httpx.HTTPError, OaiError) as exc:
            error = f"{type(exc).__name__}: {exc}"
        logger.warning("Live harvest failed (%s); using the saved sample instead.", error)
    else:
        error = ""

    storage.set_meta("other_handles", "{}")
    records = load_sample(sample_file)
    # Re-classify, so edits to resource_types.toml also apply to the sample.
    records = [r.model_copy(update={"resource_type": classifier.classify(r.fields)}) for r in records]
    return HarvestResult(storage.replace_records(records, "sample"), "sample", error)


def other_handles(harvester: OaiHarvester, raws: list[RawRecord]) -> dict[str, dict[str, str]]:
    """Handles that publications may cite but that are not resources.

    Communities and collections (from the OAI sets) and withdrawn or deleted
    items. Citations of these explain why some works cannot be linked to a
    single resource.
    """
    found: dict[str, dict[str, str]] = {}
    try:
        sets = harvester.list_sets()
    except (httpx.HTTPError, OaiError) as exc:
        logger.warning("Could not list OAI sets: %s", exc)
        sets = {}
    for spec, name in sets.items():
        handle = set_handle(spec)
        if handle:
            kind = "community" if spec.startswith("com_") else "collection"
            found[handle] = {"kind": kind, "name": name}
    for raw in raws:
        if raw.deleted and raw.handle:
            found[raw.handle] = {"kind": "withdrawn", "name": "Withdrawn or deleted record"}
    return found
