"""Source adapters against mocked HTTP (no network)."""

import httpx
import pytest

from repo_health.http import PoliteClient
from repo_health.reuse.base import QuotaExhausted
from repo_health.reuse.crossref import CrossrefSource, strip_jats
from repo_health.reuse.openalex import OpenAlexSource, abstract_from_inverted_index

OPENALEX_ITEM = {
    "id": "https://openalex.org/W1",
    "doi": "https://doi.org/10.1/abc",
    "title": "ASR for isiZulu",
    "publication_year": 2024,
    "type": "article",
    "primary_location": {"landing_page_url": "https://example.org/paper"},
    "locations": [{"landing_page_url": "https://example.org/paper", "pdf_url": None}],
    "abstract_inverted_index": {"We": [0], "used": [1], "NCHLT": [2]},
}


def client(handler):
    return PoliteClient(min_interval=0, retries=0, transport=httpx.MockTransport(handler), sleep=lambda s: None)


def test_openalex_builds_an_or_phrase_query_and_parses_works():
    seen = {}

    def handler(request):
        seen.update(request.url.params)
        return httpx.Response(200, json={"meta": {"count": 1}, "results": [OPENALEX_ITEM]})

    works = OpenAlexSource(http=client(handler), api_key="k").search(["20.500.12185/1", 'A "quoted" title'])
    assert seen["search"] == '"20.500.12185/1" OR "A  quoted  title"'
    assert seen["api_key"] == "k"
    work = works[0]
    assert (work.work_id, work.doi, work.year, work.link) == (
        "https://openalex.org/W1", "10.1/abc", 2024, "https://doi.org/10.1/abc"
    )
    assert work.abstract == "We used NCHLT"


def test_abstract_is_rebuilt_from_the_inverted_index():
    assert abstract_from_inverted_index({"b": [1], "a": [0, 2]}) == "a b a"
    assert abstract_from_inverted_index(None) == ""


def test_openalex_retries_short_rate_limits_when_budget_remains():
    responses = iter([
        httpx.Response(429, headers={"x-ratelimit-remaining-usd": "0.05"}),
        httpx.Response(200, json={"meta": {"count": 0}, "results": []}),
    ])
    sleeps = []
    source = OpenAlexSource(http=client(lambda r: next(responses)), sleep=sleeps.append)
    assert source.search(["x"]) == []
    assert sleeps == [5.0]


def test_openalex_stops_when_the_daily_budget_is_spent():
    response = httpx.Response(429, headers={"x-ratelimit-remaining-usd": "0"})
    source = OpenAlexSource(http=client(lambda r: response), sleep=lambda s: None)
    with pytest.raises(QuotaExhausted, match="OPENALEX_API_KEY"):
        source.search(["x"])


def test_crossref_parses_works_and_strips_jats():
    item = {
        "DOI": "10.2/xyz", "title": ["Corpus study"], "type": "journal-article",
        "issued": {"date-parts": [[2021, 5]]}, "abstract": "<jats:p>We use the <jats:italic>NCHLT</jats:italic> corpus.</jats:p>",
        "URL": "https://doi.org/10.2/xyz",
    }
    source = CrossrefSource(http=client(lambda r: httpx.Response(200, json={"message": {"items": [item]}})))
    work = source.search(["NCHLT corpus"])[0]
    assert (work.work_id, work.title, work.year) == ("10.2/xyz", "Corpus study", 2021)
    assert work.abstract == "We use the NCHLT corpus."
    assert strip_jats("<a>x &amp; y</a>") == "x & y"


def test_openalex_waits_for_the_daily_reset_instead_of_stopping():
    responses = iter([
        httpx.Response(429, headers={"x-ratelimit-remaining-usd": "0", "x-ratelimit-reset": "7200"}),
        httpx.Response(200, json={"meta": {"count": 0}, "results": []}),
    ])
    now = [0.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    source = OpenAlexSource(http=client(lambda r: next(responses)), sleep=sleep, clock=lambda: now[0],
                            wait_for_budget=True)
    assert source.search(["x"]) == []
    assert sum(sleeps) == 7260.0  # the reset time plus a minute of margin
    assert max(sleeps) <= 300  # in short steps, so a sleeping laptop does not overshoot


def test_openalex_in_wait_mode_retries_network_errors():
    calls = iter([httpx.ConnectError("down"), httpx.Response(200, json={"meta": {"count": 0}, "results": []})])

    def handler(request):
        item = next(calls)
        if isinstance(item, Exception):
            raise item
        return item

    sleeps = []
    source = OpenAlexSource(http=client(handler), sleep=sleeps.append, wait_for_budget=True)
    assert source.search(["x"]) == [] and sleeps == [30.0]
