import httpx
import pytest

from repo_health.harvesting.normalise import TypeClassifier, normalise
from repo_health.harvesting.oai import OaiHarvester
from repo_health.harvesting.service import harvest
from repo_health.harvesting.xoai import REDACTED, OaiError, parse_page
from repo_health.http import PoliteClient
from repo_health.storage import Storage


@pytest.fixture
def page_xml(fixtures_dir):
    return (fixtures_dir / "xoai_page.xml").read_text(encoding="utf-8")


@pytest.fixture
def classifier(config_dir):
    return TypeClassifier.from_file(config_dir / "resource_types.toml")


def test_parses_metadata_files_and_resumption_token(page_xml):
    page = parse_page(page_xml)
    assert page.resumption_token == "xoai////100"
    assert page.complete_list_size == 571
    first = page.records[0]
    assert first.handle == "20.500.12185/459"
    assert first.fields["dc.title"] == ["Lwazi isiNdebele TTS corpus"]
    assert first.fields["dc.language.iso"] == ["nbl"]
    assert first.fields["dc.media.type"] == ["Speech"]
    assert first.original_files == 1  # thumbnails are not counted
    assert first.access_status == "open.access"
    assert page.records[-1].deleted


def test_contact_emails_are_never_stored(page_xml):
    for record in parse_page(page_xml).records:
        assert all(v == REDACTED for v in record.fields.get("dc.contact.email", []))


def test_oai_errors_are_reported():
    xml = (
        '<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">'
        '<error code="badResumptionToken">expired</error></OAI-PMH>'
    )
    with pytest.raises(OaiError, match="badResumptionToken"):
        parse_page(xml)


def test_normalise_maps_languages_type_and_redacts_contact_names(page_xml, classifier):
    record = normalise(parse_page(page_xml).records[0], classifier)
    assert record.languages == ["nr"]
    assert record.resource_type == "speech"
    assert record.islrn == "553-170-787-191-6"
    assert record.url == "https://hdl.handle.net/20.500.12185/459"
    assert record.fields["dc.contact.name"] == [REDACTED]


@pytest.mark.parametrize(
    "fields, expected",
    [
        ({"dc.media.category": ["String embeddings"], "dc.type": ["Modules"]}, "model"),
        ({"dc.media.category": ["Pronunciation dictionaries"], "dc.type": ["Data"]}, "dictionary"),
        ({"dc.media.type": ["Speech"], "dc.type": ["Data"]}, "speech"),
        ({"dc.type": ["Modules"], "dc.media.category": ["Lemmatiser"]}, "tool"),
        ({"dc.title": ["DictionaryMaker"], "dc.media.category": ["Speech recognition"]}, "tool"),
        ({"dc.media.category": ["Monolingual text corpora: Annotated"]}, "corpus"),
        ({}, "other"),
    ],
)
def test_resource_types_come_from_the_config_file(classifier, fields, expected):
    assert classifier.classify(fields) == expected


class FakeHttp:
    def __init__(self, pages):
        self.pages = list(pages)
        self.calls = []

    def get(self, url, params=None):
        self.calls.append(params)
        if isinstance(self.pages[0], Exception):
            raise self.pages.pop(0)
        return httpx.Response(200, text=self.pages.pop(0))


def test_harvester_follows_resumption_tokens_and_skips_deleted(page_xml):
    last_page = page_xml.replace(
        '<resumptionToken completeListSize="571" cursor="0">xoai////100</resumptionToken>', ""
    )
    http = FakeHttp([page_xml, last_page])
    records = list(OaiHarvester(http, "https://example.org/oai").iter_records())
    assert len(records) == 6  # 3 live records per page, the deleted one skipped
    assert http.calls[1] == {"verb": "ListRecords", "resumptionToken": "xoai////100"}


def test_harvest_falls_back_to_the_sample_when_offline(tmp_path, classifier):
    from repo_health.settings import Settings

    storage = Storage(tmp_path / "db.sqlite3")
    http = FakeHttp([httpx.ConnectError("no network")])
    result = harvest(OaiHarvester(http), classifier, storage, Settings().sample_file)
    assert result.source == "sample"
    assert result.count == 50
    assert "ConnectError" in result.error
    assert storage.meta()["records_source"] == "sample"


def test_polite_client_identifies_itself_and_waits_between_requests():
    seen, sleeps = [], []
    clock = iter([0.0, 0.0, 0.2, 0.2]).__next__

    def handler(request):
        seen.append(request.headers["user-agent"])
        return httpx.Response(200, text="ok")

    client = PoliteClient(
        min_interval=1.0, transport=httpx.MockTransport(handler), sleep=sleeps.append, clock=clock
    )
    client.get("https://example.org/a")
    client.get("https://example.org/b")
    assert all(ua.startswith("RepositoryImpactHealth/") for ua in seen)
    assert sleeps == [pytest.approx(0.8)]


def test_polite_client_retries_server_errors():
    responses = iter([httpx.Response(503), httpx.Response(200, text="ok")])
    client = PoliteClient(
        min_interval=0, transport=httpx.MockTransport(lambda r: next(responses)), sleep=lambda s: None
    )
    assert client.get("https://example.org").text == "ok"


def test_sets_become_collection_and_community_handles():
    from repo_health.harvesting.xoai import parse_sets, set_handle

    xml = (
        '<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><ListSets>'
        "<set><setSpec>com_20.500.12185_1</setSpec><setName>Agency</setName></set>"
        "<set><setSpec>col_20.500.12185_7</setSpec><setName>Resource Catalogue</setName></set>"
        "</ListSets></OAI-PMH>"
    )
    page = parse_sets(xml)
    assert page.sets == {"com_20.500.12185_1": "Agency", "col_20.500.12185_7": "Resource Catalogue"}
    assert set_handle("col_20.500.12185_7") == "20.500.12185/7"
    assert set_handle("other") is None


def test_record_headers_keep_their_sets(page_xml):
    first = parse_page(page_xml).records[0]
    assert "col_20.500.12185_7" in first.sets
