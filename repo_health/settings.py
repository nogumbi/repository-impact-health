"""Paths and settings, overridable with environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE_DIR = Path(__file__).parent
CONFIG_DIR = PACKAGE_DIR / "config"


def _path(env: str, default: Path) -> Path:
    return Path(os.environ.get(env, default))


@dataclass(frozen=True)
class Settings:
    database: Path = field(default_factory=lambda: _path("RIH_DATABASE", Path("repository_health.sqlite3")))
    rules_file: Path = field(default_factory=lambda: _path("RIH_RULES_FILE", CONFIG_DIR / "metadata_rules.toml"))
    types_file: Path = field(default_factory=lambda: _path("RIH_TYPES_FILE", CONFIG_DIR / "resource_types.toml"))
    reuse_file: Path = field(default_factory=lambda: _path("RIH_REUSE_FILE", CONFIG_DIR / "reuse.toml"))
    sample_file: Path = field(default_factory=lambda: _path("RIH_SAMPLE_FILE", PACKAGE_DIR / "data" / "sample_records.json"))
    oai_base_url: str = field(
        default_factory=lambda: os.environ.get("RIH_OAI_URL", "https://repo.sadilar.org/server/oai/request")
    )
    # Optional. Without a key, OpenAlex allows a small shared daily budget per IP address.
    openalex_api_key: str | None = field(default_factory=lambda: os.environ.get("OPENALEX_API_KEY") or None)
