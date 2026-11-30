"""Live integration test. Run with ``pytest -m integration``.

Makes a handful of read-only requests (one OAI-PMH page, one OpenAlex query,
one Crossref query). Skipped automatically when the network is unavailable.
"""

import httpx
import pytest

from repo_health.harvesting.normalise import TypeClassifier, normalise
from repo_health.harvesting.oai import DEFAULT_BASE_URL
from repo_health.harvesting.xoai import parse_page
from repo_health.http import PoliteClient
from repo_health.reuse.base import QuotaExhausted
from repo_health.reuse.crossref import CrossrefSource
from repo_health.reuse.openalex import OpenAlexSource

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def http():
    client = PoliteClient(min_interval=1.0, retries=1)
    try:
        client.get(DEFAULT_BASE_URL, params={"verb": "Identify"})
    except httpx.HTTPError as exc:
        pytest.skip(f"Repository not reachable: {exc}")
    yield client
    client.close()


def test_live_harvest_first_page_and_live_sources(http, config_dir):
    response = http.get(DEFAULT_BASE_URL, params={"verb": "ListRecords", "metadataPrefix": "xoai"})
    page = parse_page(response.text)
    assert page.resumption_token and page.complete_list_size > 500
    classifier = TypeClassifier.from_file(config_dir / "resource_types.toml")
    records = [normalise(r, classifier) for r in page.records if not r.deleted]
    assert all(r.handle.startswith("20.500.12185/") and r.title for r in records)

    try:
        works = OpenAlexSource(http=http).search(["20.500.12185"])
        assert works and all(w.work_id.startswith("https://openalex.org/") for w in works)
    except QuotaExhausted as exc:
        pytest.skip(str(exc))

    works = CrossrefSource(http=http, rows=5).search(["NCHLT speech corpus"])
    assert works and all(w.source == "crossref" for w in works)
