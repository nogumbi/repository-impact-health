import csv
import io
import json

import pytest
from fastapi.testclient import TestClient

from conftest import make_record
from repo_health.api.app import create_app
from repo_health.harvesting.normalise import TypeClassifier
from repo_health.models import Confidence, Evidence
from repo_health.reports import ReportService
from repo_health.reuse.base import Work
from repo_health.reuse.finder import ReuseFinder
from repo_health.reuse.matching import ReuseSettings
from repo_health.rules import RuleSet, RulesEngine
from repo_health.storage import Storage
from test_reuse import FakeSource, paper


@pytest.fixture
def storage(tmp_path):
    storage = Storage(tmp_path / "db.sqlite3")
    storage.replace_records(
        [
            make_record("20.500.12185/1"),
            make_record("20.500.12185/2", title="Setswana lexicon", languages=["tn"], resource_type="dictionary",
                        fields={"dc.subject": None, "dc.rights.license": None}),
            make_record("20.500.12185/3", title="Venda tool", languages=["ve"], resource_type="tool",
                        downloadable_files=0, fields={"dc.subject": None}),
        ],
        source="sample",
    )
    storage.add_evidence(
        [
            Evidence(handle="20.500.12185/1", source="openalex", work_id="W1", work_title="ASR for isiZulu",
                     year=2024, link="https://doi.org/10.1/x", confidence=Confidence.HIGH, matched_on="handle",
                     matched_text="20.500.12185/1", snippet="full text"),
            Evidence(handle="20.500.12185/1", source="crossref", work_id="W2", work_title="Another paper",
                     year=2022, link="https://doi.org/10.1/y", confidence=Confidence.MEDIUM, matched_on="title",
                     matched_text="NCHLT isiZulu Speech Corpus", snippet="abstract: ... NCHLT isiZulu Speech Corpus ..."),
        ]
    )
    return storage


@pytest.fixture
def client(storage, config_dir):
    rules = RuleSet.from_file(config_dir / "metadata_rules.toml")
    reports = ReportService(
        storage, RulesEngine(rules), rules, TypeClassifier.from_file(config_dir / "resource_types.toml")
    )
    return TestClient(create_app(reports=reports))


def test_status(client):
    body = client.get("/api/status").json()
    assert body["records"] == 3 and body["records_source"] == "sample"


def test_reuse_summary_and_top_resources(client):
    body = client.get("/api/reuse").json()
    assert body["resources_with_evidence"] == 1
    assert body["percent_with_evidence"] == 33.3
    assert body["resources_with_high_confidence"] == 1
    top = body["top"][0]
    assert top["handle"] == "20.500.12185/1"
    assert (top["works"], top["high_works"], top["medium_works"]) == (2, 1, 1)
    assert top["languages"] == ["isiZulu"]


def test_reuse_detail_shows_the_evidence_for_every_work(client):
    body = client.get("/api/reuse/20.500.12185/1").json()
    assert [w["work_id"] for w in body["works"]] == ["W1", "W2"]
    assert body["works"][0]["confidence"] == "high"
    match = body["works"][1]["matches"][0]
    assert match["matched_on"] == "title" and "NCHLT isiZulu Speech Corpus" in match["evidence"]


def test_unknown_handle_is_404(client):
    assert client.get("/api/reuse/20.500.12185/999").status_code == 404


def test_metadata_health(client):
    body = client.get("/api/metadata-health").json()
    assert body["records"] == 3
    assert body["mandatory_complete"] == 1
    assert body["failures"][0]["rule_id"] == "subject" and body["failures"][0]["count"] == 2
    assert body["records_list"][0]["score"] <= body["records_list"][-1]["score"]


def test_fix_list_csv_is_sorted_worst_first_with_advice(client):
    response = client.get("/api/metadata-health/fix-list.csv")
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert {(r["handle"], r["rule"]) for r in rows} == {
        ("20.500.12185/2", "Subject or keywords"),
        ("20.500.12185/2", "Licence"),
        ("20.500.12185/3", "Subject or keywords"),
        ("20.500.12185/3", "Downloadable file or link"),
    }
    assert rows[0]["severity"] == "mandatory"
    assert all(r["how_to_fix"] for r in rows)


def test_coverage_matrix_and_gaps(client):
    body = client.get("/api/coverage").json()
    assert len(body["languages"]) == 11
    assert body["matrix"]["zu"]["speech"] == 1
    assert body["matrix"]["tn"]["dictionary"] == 1
    gap = body["gaps"][0]
    assert gap["shortfall"] == 1 and gap["best_count"] == 1


def test_rules_endpoint_lists_the_loaded_rules(client):
    ids = [r["id"] for r in client.get("/api/rules").json()]
    assert "licence" in ids and "contact_email" in ids


def test_running_one_source_keeps_other_sources_evidence(storage, config_dir):
    settings = ReuseSettings.from_file(config_dir / "reuse.toml")
    corpus = [paper("W9", "Paper", abstract="Uses 20.500.12185/2.")]
    ReuseFinder([FakeSource(corpus, name="openalex")], storage, settings).run(storage.records())
    sources = {e.source for e in storage.evidence()}
    assert sources == {"openalex", "crossref"}
    assert {e.work_id for e in storage.evidence() if e.source == "openalex"} == {"W9"}
    report = json.loads(storage.meta()["reuse_report"])
    assert [s["source"] for s in report["sources"]] == ["openalex"]


def test_unlinked_works_and_key_findings(storage, client):
    mentions = [
        {"work_id": "W1", "title": "ASR for isiZulu", "year": 2024, "link": "", "abstract": ""},
        {"work_id": "W5", "title": "Uses the catalogue", "year": 2021, "link": "", "abstract": ""},
        {"work_id": "W6", "title": "Unknown", "year": 2020, "link": "", "abstract": ""},
    ]
    links = [{"work_id": "W5", "title": "Uses the catalogue", "year": 2021, "link": "",
              "handle": "20.500.12185/7", "kind": "collection", "name": "Resource Catalogue"}]
    sources = [{"source": "openalex", "identifier_searched": 3, "complete": True},
               {"source": "crossref", "complete": True}]
    storage.set_meta("reuse_report", json.dumps(
        {"sources": sources, "repository_mentions": mentions, "other_handle_links": links}))

    body = client.get("/api/reuse").json()
    unlinked = body["unlinked"]
    assert (unlinked["count"], unlinked["linked_count"]) == (2, 1)
    assert {r["reason"]: r["count"] for r in unlinked["reasons"]} == {"collection": 1, "no_public_record": 1}
    assert unlinked["reasons"][0]["works"][0]["cites"] == ["Resource Catalogue (20.500.12185/7)"]
    assert body["search_complete"] is True
    findings = body["key_findings"]
    assert 3 <= len(findings) <= 4
    assert findings[-1] == "OpenAlex full-text coverage is incomplete, so these are lower bounds."
    assert "3 publications" in findings[0] and "every one of them" in findings[0]
    assert "1 of them can be traced" in findings[1] and "1 cite a whole collection" in findings[1]
    assert not any("—" in f or "–" in f for f in findings)


def test_low_confidence_matches_are_shown_but_not_counted(storage, client):
    storage.add_evidence([Evidence(
        handle="20.500.12185/2", source="crossref", work_id="W7", work_title="Setswana lexicon",
        confidence=Confidence.LOW, matched_on="title", matched_text="Setswana lexicon",
        snippet="title: Setswana lexicon", note="Describes the resource.")])
    body = client.get("/api/reuse").json()
    assert body["resources_with_evidence"] == 1
    assert body["low_confidence_matches"] == 1
    row = next(r for r in body["resources"] if r["handle"] == "20.500.12185/2")
    assert (row["works"], row["low_works"]) == (0, 1)
    assert all(r["works"] > 0 for r in body["top"])
    detail = client.get("/api/reuse/20.500.12185/2").json()
    assert detail["works"][0]["matches"][0]["note"] == "Describes the resource."


def test_findings_section_is_regenerated_between_markers(storage, config_dir, tmp_path):
    from repo_health.findings import findings_markdown, write_findings

    rules = RuleSet.from_file(config_dir / "metadata_rules.toml")
    reports = ReportService(storage, RulesEngine(rules), rules,
                            TypeClassifier.from_file(config_dir / "resource_types.toml"))
    markdown = findings_markdown(reports, "2026-11-30")
    assert "**Key findings**" in markdown and "—" not in markdown and "–" not in markdown
    readme = tmp_path / "README.md"
    readme.write_text("# T\n\n<!-- findings:start -->\nold\n<!-- findings:end -->\n\nRest\n")
    write_findings(readme, markdown)
    text = readme.read_text()
    assert "old" not in text and "**Key findings**" in text and text.endswith("Rest\n")
    with pytest.raises(ValueError, match="markers"):
        write_findings(tmp_path / "no.md" if (tmp_path / "no.md").write_text("x") else readme, markdown)
