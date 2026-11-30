from pathlib import Path

import pytest

from repo_health.models import Record
from repo_health.settings import CONFIG_DIR

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def config_dir() -> Path:
    return CONFIG_DIR


def make_record(handle: str = "20.500.12185/1", **overrides) -> Record:
    """A record that passes every default rule, unless overridden."""
    fields = {
        "dc.title": ["NCHLT isiZulu Speech Corpus"],
        "dc.contributor.author": ["A. Researcher"],
        "dc.date.issued": ["2014-01-01"],
        "dc.subject": ["speech corpora"],
        "dc.language.iso": ["zul"],
        "dc.publisher": ["CSIR"],
        "dc.description": ["Orthographically transcribed broadband speech from 200 speakers."],
        "dc.contact.name": ["[redacted]"],
        "dc.contact.email": ["[redacted]"],
        "dc.rights.license": ["CC BY 3.0"],
        "dc.identifier.islrn": ["553-170-787-191-6"],
        "dc.identifier.citation": ["Barnard et al. 2014."],
    }
    fields.update(overrides.pop("fields", {}))
    fields = {k: v for k, v in fields.items() if v is not None}
    data = {
        "handle": handle,
        "title": fields.get("dc.title", [""])[0],
        "languages": ["zu"],
        "resource_type": "speech",
        "downloadable_files": 1,
        "islrn": fields.get("dc.identifier.islrn", [""])[0],
        "fields": fields,
    }
    data.update(overrides)
    return Record(**data)
