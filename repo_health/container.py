"""Composition root: builds the object graph from settings.

This is the only place that chooses concrete classes. The CLI and the API
receive ready-made objects, and tests build their own with fakes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .harvesting.normalise import TypeClassifier
from .harvesting.oai import OaiHarvester
from .http import PoliteClient
from .reuse.base import ReuseSource
from .reuse.cached import CachedSource
from .reuse.crossref import CrossrefSource
from .reuse.matching import ReuseSettings
from .reuse.openalex import OpenAlexSource
from .rules import RuleSet, RulesEngine
from .settings import Settings
from .storage import Storage

SOURCE_FACTORIES = {
    # Crossref first: it is free and cached, so its evidence is rebuilt at once
    # even when an OpenAlex run then waits hours for its daily budget.
    "crossref": lambda s, wait=False: CrossrefSource(),
    "openalex": lambda s, wait=False: OpenAlexSource(api_key=s.openalex_api_key, wait_for_budget=wait),
}


@dataclass
class Container:
    settings: Settings = field(default_factory=Settings)

    def __post_init__(self) -> None:
        self.storage = Storage(self.settings.database)
        self.classifier = TypeClassifier.from_file(self.settings.types_file)
        self.rules = RuleSet.from_file(self.settings.rules_file)
        self.engine = RulesEngine(self.rules)
        self.reuse_settings = ReuseSettings.from_file(self.settings.reuse_file)

    def harvester(self) -> OaiHarvester:
        return OaiHarvester(PoliteClient(min_interval=1.0), self.settings.oai_base_url)

    def sources(self, names: list[str], max_requests: int | None = None, wait: bool = False) -> list[ReuseSource]:
        unknown = set(names) - SOURCE_FACTORIES.keys()
        if unknown:
            raise ValueError(f"Unknown source(s): {', '.join(sorted(unknown))}. Known: {', '.join(SOURCE_FACTORIES)}.")
        order = [n for n in SOURCE_FACTORIES if n in names]
        return [CachedSource(SOURCE_FACTORIES[n](self.settings, wait), self.storage, max_requests) for n in order]
