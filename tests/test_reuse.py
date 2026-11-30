import json

import pytest

from conftest import make_record
from repo_health.models import Confidence
from repo_health.reuse.base import QuotaExhausted, ReuseSource, Work
from repo_health.reuse.cached import CachedSource
from repo_health.reuse.finder import ReuseFinder
from repo_health.reuse.matching import (
    ReuseSettings,
    confidence_for,
    contains_phrase,
    exclusion_reason,
    is_distinctive_title,
    snippet,
    visible_matches,
)
from repo_health.storage import Storage


@pytest.fixture
def settings(config_dir):
    return ReuseSettings.from_file(config_dir / "reuse.toml")


@pytest.fixture
def storage(tmp_path):
    return Storage(tmp_path / "db.sqlite3")


# Matching and confidence ------------------------------------------------------


def test_identifier_matches_are_high_and_title_matches_medium():
    assert confidence_for("handle") == Confidence.HIGH
    assert confidence_for("islrn") == Confidence.HIGH
    assert confidence_for("doi") == Confidence.HIGH
    assert confidence_for("title") == Confidence.MEDIUM


@pytest.mark.parametrize(
    "text, phrase, expected",
    [
        ("Data from hdl.handle.net/20.500.12185/459.", "20.500.12185/459", True),
        ("Data from 20.500.12185/4590", "20.500.12185/459", False),  # whole words only
        ("We used the NCHLT  isiZulu speech-corpus.", "NCHLT isiZulu Speech Corpus", True),
        ("We used the NCHLT isiXhosa Speech Corpus", "NCHLT isiZulu Speech Corpus", False),
        ("Trained on the Tshivenḓa data", "Tshivenda data", True),  # diacritics ignored
    ],
)
def test_phrase_matching(text, phrase, expected):
    assert contains_phrase(text, phrase) is expected


@pytest.mark.parametrize(
    "title, expected",
    [
        ("NCHLT isiZulu Speech Corpus", True),
        ("Lwazi isiNdebele TTS corpus", True),
        ("Afrikaans word embeddings", False),  # every word is generic
        ("Lemmatiser", False),  # too short
        ("isiZulu text corpus", False),
    ],
)
def test_only_distinctive_titles_are_matched(settings, title, expected):
    assert is_distinctive_title(title, settings) is expected


def test_visible_matches_show_where_the_match_was_found(settings):
    record = make_record(fields={"dc.title": ["NCHLT isiZulu Speech Corpus"]})
    work = Work(
        "fake", "W1", "ASR for isiZulu",
        abstract="We train acoustic models on the NCHLT isiZulu Speech Corpus (hdl 20.500.12185/1).",
    )
    matches = {m.matched_on: m for m in visible_matches(work, record, settings)}
    assert set(matches) == {"handle", "title"}
    assert matches["title"].found_in == "abstract"
    assert "NCHLT isiZulu Speech Corpus" in matches["title"].snippet


def test_snippet_keeps_the_original_text():
    text = "Intro. " * 30 + "We used the Lwazi ASR corpus for training."
    assert "Lwazi ASR corpus" in snippet(text, "lwazi asr corpus")
    assert snippet(text, "lwazi asr corpus").startswith("...")


def test_mirrors_own_records_and_listed_works_are_not_reuse(settings):
    record = make_record(title="Lwazi English ASR corpus", fields={"dc.title": ["Lwazi English ASR corpus"]})
    mirror = Work("openalex", "W1", "Lwazi English ASR corpus", type="dataset")
    own = Work("openalex", "W2", "Something", link="https://repo.sadilar.org/handle/20.500.12185/1")
    paper = Work("openalex", "W3", "The Reusability of Resources", doi="10.5334/johd.523")
    reuse = Work("openalex", "W4", "Speech recognition with Lwazi English ASR corpus", type="article")
    assert "copy" in exclusion_reason(mirror, record, settings)
    assert "own record" in exclusion_reason(own, record, settings)
    assert "case study" in exclusion_reason(paper, record, settings)
    assert exclusion_reason(reuse, record, settings) is None


# Finder with fake sources -----------------------------------------------------


class FakeSource(ReuseSource):
    """Searches an in-memory corpus. ``hidden`` text is searchable but not returned."""

    def __init__(self, corpus, name="fake", full_text=True, max_phrases=8, identifiers=True):
        self.corpus = corpus
        self.name = name
        self.searches_full_text = full_text
        self.searches_identifiers = identifiers
        self.max_phrases_per_query = max_phrases
        self.queries = []

    def search(self, phrases):
        self.queries.append(list(phrases))
        hits = []
        for work, hidden in self.corpus:
            text = " ".join([work.title, work.abstract, hidden if self.searches_full_text else ""])
            if any(contains_phrase(text, p) for p in phrases):
                hits.append(work)
        return hits


def paper(work_id, title, abstract="", hidden="", type_="article"):
    return (Work("fake", work_id, title, abstract=abstract, year=2024, link=f"https://example.org/{work_id}", type=type_), hidden)


def records(n):
    return [
        make_record(f"20.500.12185/{i}", title=f"Generic resource {i}", fields={"dc.title": [f"Generic resource {i}"], "dc.identifier.islrn": None}, islrn="")
        for i in range(1, n + 1)
    ]


def test_group_testing_attributes_full_text_citations_to_the_right_record(storage, settings):
    recs = records(16)
    corpus = [
        paper("W1", "Speech recognition for isiZulu", hidden="Data: hdl.handle.net/20.500.12185/7"),
        paper("W2", "Unrelated", hidden="nothing here"),
    ]
    source = FakeSource(corpus)
    report = ReuseFinder([source], storage, settings).run(recs)

    evidence = storage.evidence()
    assert [(e.handle, e.work_id, e.confidence, e.matched_on) for e in evidence] == [
        ("20.500.12185/7", "W1", Confidence.HIGH, "handle")
    ]
    assert "full text" in evidence[0].snippet
    assert report.sources[0].identifier_searched == 16
    # Far fewer than one query per record: prefix + 2 groups + one split path.
    identifier_queries = [q for q in source.queries if q != ["20.500.12185"]]
    assert len(identifier_queries) < 16


def test_full_text_hits_are_not_trusted_for_sources_without_full_text(storage, settings):
    corpus = [paper("W1", "Speech recognition", hidden="Data: 20.500.12185/3")]
    source = FakeSource(corpus, full_text=False)
    ReuseFinder([source], storage, settings).run(records(4))
    assert storage.evidence() == []


def test_title_matches_need_the_exact_title_in_visible_text(storage, settings):
    recs = [make_record("20.500.12185/1", title="NCHLT isiZulu Speech Corpus")]
    corpus = [
        paper("W1", "Acoustic models", abstract="Trained on the NCHLT isiZulu Speech Corpus."),
        paper("W2", "Other work", hidden="NCHLT isiZulu Speech Corpus"),  # full text only: not shown
        paper("W3", "NCHLT isiZulu Speech Corpus", type_="dataset"),  # a copy of the resource
    ]
    ReuseFinder([FakeSource(corpus, identifiers=False)], storage, settings).run(recs)
    evidence = storage.evidence()
    assert [(e.work_id, e.confidence, e.matched_on) for e in evidence] == [("W1", Confidence.MEDIUM, "title")]
    assert evidence[0].snippet.startswith("abstract: ")


def test_generic_titles_are_never_searched(storage, settings):
    recs = [make_record("20.500.12185/1", title="Afrikaans word embeddings")]
    source = FakeSource([], identifiers=False)
    report = ReuseFinder([source], storage, settings).run(recs)
    assert report.sources[0].title_eligible == 0


def test_new_sources_plug_in_without_changing_the_finder(storage, settings):
    corpus = [paper("W9", "Paper", abstract="See 553-170-787-191-6 for the data.")]
    first, second = FakeSource([], name="first"), FakeSource(corpus, name="second", full_text=False)
    ReuseFinder([first, second], storage, settings).run([make_record("20.500.12185/1")])
    assert [(e.source, e.matched_on) for e in storage.evidence()] == [("second", "islrn")]


def test_cache_makes_reruns_free_and_budgets_stop_cleanly(storage, settings):
    corpus = [paper("W1", "Paper", hidden="20.500.12185/2")]
    inner = FakeSource(corpus)

    limited = CachedSource(inner, storage, max_requests=2)
    report = ReuseFinder([limited], storage, settings).run(records(16))
    assert report.sources[0].complete is False
    assert "budget" in report.sources[0].stopped_reason

    resumed = CachedSource(inner, storage)
    report = ReuseFinder([resumed], storage, settings).run(records(16))
    assert report.sources[0].complete is True
    assert resumed.cached_queries == 2  # the first two answers came from SQLite
    assert [e.handle for e in storage.evidence()] == ["20.500.12185/2"]

    again = CachedSource(inner, storage, max_requests=0)
    ReuseFinder([again], storage, settings).run(records(16))
    assert again.network_queries == 0


def test_quota_errors_from_a_source_are_reported(storage, settings):
    class Exhausted(FakeSource):
        def search(self, phrases):
            raise QuotaExhausted("OpenAlex daily budget used up.")

    report = ReuseFinder([Exhausted([])], storage, settings).run(records(2))
    assert report.sources[0].stopped_reason == "OpenAlex daily budget used up."
    assert json.loads(storage.meta()["reuse_report"])["sources"][0]["complete"] is False


def test_repository_wide_mentions_exclude_the_case_study_paper(storage, settings):
    corpus = [
        paper("W1", "A paper", hidden="20.500.12185/1"),
        (Work("fake", "W2", "The Reusability of Resources", doi="10.5334/johd.523"), "20.500.12185/1"),
    ]
    report = ReuseFinder([FakeSource(corpus)], storage, settings).run(records(1))
    assert [w["work_id"] for w in report.repository_mentions] == ["W1"]


def test_repository_wide_mentions_exclude_copies_of_any_resource(storage, settings):
    recs = [make_record("20.500.12185/1", title="Lwazi English ASR corpus")]
    corpus = [
        paper("W1", "Lwazi English ASR corpus", abstract="Copy of 20.500.12185/1", type_="dataset"),
        paper("W2", "Speech recognition paper", hidden="20.500.12185/1"),
    ]
    report = ReuseFinder([FakeSource(corpus)], storage, settings).run(recs)
    assert [w["work_id"] for w in report.repository_mentions] == ["W2"]


# Title match review rules ------------------------------------------------------

from repo_health.reuse.matching import assess_title_match, has_acronym  # noqa: E402


@pytest.mark.parametrize(
    "resource_title, work_title, expected",
    [
        # Specific title found in another paper: counted.
        ("NCHLT isiZulu Speech Corpus", "Acoustic models for isiZulu", Confidence.MEDIUM),
        ("Lwazi III English TTS Corpus", "Child speech synthesis", Confidence.MEDIUM),
        # Only one specific word and no acronym: could be a coincidence.
        ("English-IsiNdebele Glossary of Medical Terms", "Compiling specialised glossaries", Confidence.LOW),
        # The work is the paper that describes the resource.
        ("South African Directory Enquiries (SADE) Name Corpus",
         "The South African directory enquiries (SADE) name corpus", Confidence.LOW),
        ("Corpus of multilingual code-switched soap opera speech",
         "A First South African Corpus of Multilingual Code-switched Soap Opera Speech", Confidence.LOW),
    ],
)
def test_title_matches_are_reviewed(settings, resource_title, work_title, expected):
    record = make_record(title=resource_title)
    confidence, note = assess_title_match(Work("fake", "W", work_title), record, settings)
    assert confidence == expected
    assert bool(note) == (expected == Confidence.LOW)


def test_language_names_are_not_acronyms():
    assert has_acronym("NCHLT corpus") and has_acronym("(SAMuLCAT)")
    assert not has_acronym("English-IsiNdebele Glossary") and not has_acronym("isiZulu TTS")


def test_low_confidence_title_matches_are_kept_with_a_note(storage, settings):
    recs = [make_record("20.500.12185/1", title="English-IsiNdebele Glossary of Medical Terms")]
    corpus = [paper("W1", "Glossaries", abstract="We compiled an English-isiNdebele glossary of medical terms.")]
    ReuseFinder([FakeSource(corpus, identifiers=False)], storage, settings).run(recs)
    [evidence] = storage.evidence()
    assert evidence.confidence == Confidence.LOW and "coincidence" in evidence.note


# Works that cannot be linked to one resource ----------------------------------


def test_citations_of_collections_and_withdrawn_records_are_found(storage, settings):
    other = {
        "20.500.12185/7": {"kind": "collection", "name": "Resource Catalogue"},
        "20.500.12185/216": {"kind": "withdrawn", "name": "Withdrawn or deleted record"},
    }
    corpus = [
        paper("W1", "Uses the catalogue", hidden="see hdl.handle.net/20.500.12185/7"),
        paper("W2", "Uses a resource", hidden="20.500.12185/3"),
    ]
    report = ReuseFinder([FakeSource(corpus)], storage, settings).run(records(4), other)
    assert [(l["work_id"], l["kind"]) for l in report.other_handle_links] == [("W1", "collection")]
    assert [e.work_id for e in storage.evidence()] == ["W2"]


def test_partial_collection_links_survive_a_quota_stop(storage, settings):
    other = {f"20.500.12185/{i}": {"kind": "withdrawn", "name": "x"} for i in (900, 901, 902, 903)}
    corpus = [paper("W1", "A", hidden="20.500.12185/900"), paper("W2", "B", hidden="20.500.12185/903")]
    inner = FakeSource(corpus)
    limited = CachedSource(inner, storage, max_requests=4)
    report = ReuseFinder([limited], storage, settings).run([], other)
    assert report.sources[0].complete is False
    assert [l["work_id"] for l in report.other_handle_links] == ["W1"]


def test_one_source_waiting_does_not_hide_another_sources_evidence(storage, settings):
    """Evidence is rebuilt per source as it starts, and progress is saved as it goes."""
    recs = [make_record("20.500.12185/1", title="NCHLT isiZulu Speech Corpus")]
    cross = FakeSource([paper("W1", "Models", abstract="We used the NCHLT isiZulu Speech Corpus.")],
                       name="crossref", full_text=False, identifiers=False)
    seen_during_openalex = []

    class Watching(FakeSource):
        def search(self, phrases):
            seen_during_openalex.append({e.source for e in storage.evidence()})
            return super().search(phrases)

    ReuseFinder([cross, Watching([], name="openalex")], storage, settings).run(recs)
    assert all("crossref" in seen for seen in seen_during_openalex)
    report = json.loads(storage.meta()["reuse_report"])
    assert all(s["running"] is False for s in report["sources"])
