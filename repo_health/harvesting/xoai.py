"""Parses DSpace ``xoai`` OAI-PMH records.

The xoai format nests metadata as
``<element name="dc"><element name="rights"><element name="license">
<element name="none"><field name="value">...``: schema, element, optional
qualifier, then a language tag. It also lists the item's file bundles, which
is how download availability is measured without extra requests.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass

OAI_NS = "http://www.openarchives.org/OAI/2.0/"
XOAI_NS = "http://www.lyncode.com/xoai"
NS = {"oai": OAI_NS, "x": XOAI_NS}

# Values of these fields are personal data and are never stored.
REDACTED_FIELDS = {"dc.contact.email", "dc.contributor.email", "local.contact.email"}
REDACTED = "[redacted]"


@dataclass(frozen=True, slots=True)
class RawRecord:
    oai_identifier: str
    deleted: bool
    fields: dict[str, list[str]]
    original_files: int
    handle: str
    access_status: str
    sets: tuple[str, ...] = ()  # OAI setSpecs, for example "col_20.500.12185_7"


@dataclass(frozen=True, slots=True)
class Page:
    records: list[RawRecord]
    resumption_token: str | None
    complete_list_size: int | None


class OaiError(Exception):
    pass


def parse_page(xml_text: str) -> Page:
    root = ET.fromstring(xml_text)
    error = root.find("oai:error", NS)
    if error is not None:
        code = error.get("code", "")
        if code == "noRecordsMatch":
            return Page([], None, 0)
        raise OaiError(f"OAI-PMH error {code}: {error.text}")

    container = root.find("oai:ListRecords", NS)
    if container is None:
        raise OaiError("Response has no ListRecords element.")

    records = [_parse_record(r) for r in container.findall("oai:record", NS)]
    token_el = container.find("oai:resumptionToken", NS)
    token = (token_el.text or "").strip() if token_el is not None else ""
    size = token_el.get("completeListSize") if token_el is not None else None
    return Page(records, token or None, int(size) if size and size.isdigit() else None)


def _parse_record(record: ET.Element) -> RawRecord:
    header = record.find("oai:header", NS)
    assert header is not None
    identifier = header.findtext("oai:identifier", default="", namespaces=NS)
    deleted = header.get("status") == "deleted"
    sets = tuple(s.text or "" for s in header.findall("oai:setSpec", NS))

    fields: dict[str, list[str]] = {}
    original_files = 0
    handle = ""
    access_status = ""

    xoai = record.find("oai:metadata/x:metadata", NS)
    if xoai is not None:
        for top in xoai.findall("x:element", NS):
            name = top.get("name", "")
            if name == "bundles":
                original_files = _count_original_files(top)
            elif name == "others":
                handle = _field(top, "handle")
                status = top.find("x:element[@name='access-status']", NS)
                access_status = _field(status, "value") if status is not None else ""
            elif name not in {"repository", "license"}:
                for key, value in _walk_values(top, [name]):
                    fields.setdefault(key, []).append(value)

    for key in REDACTED_FIELDS & fields.keys():
        fields[key] = [REDACTED for _ in fields[key]]

    if not handle and ":" in identifier:
        handle = identifier.rsplit(":", 1)[1]
    return RawRecord(identifier, deleted, fields, original_files, handle, access_status, sets)


def _walk_values(element: ET.Element, path: list[str]) -> Iterator[tuple[str, str]]:
    values = [f.text or "" for f in element.findall("x:field[@name='value']", NS)]
    if values:
        # The innermost element is a language tag ("none", "en_US"): drop it.
        key = ".".join(path[:-1])
        for value in values:
            if value.strip():
                yield key, value.strip()
    for child in element.findall("x:element", NS):
        yield from _walk_values(child, [*path, child.get("name", "")])


def _count_original_files(bundles: ET.Element) -> int:
    count = 0
    for bundle in bundles.findall("x:element[@name='bundle']", NS):
        if _field(bundle, "name") == "ORIGINAL":
            count += len(bundle.findall("x:element[@name='bitstreams']/x:element", NS))
    return count


def _field(element: ET.Element | None, name: str) -> str:
    if element is None:
        return ""
    return (element.findtext(f"x:field[@name='{name}']", default="", namespaces=NS) or "").strip()


@dataclass(frozen=True, slots=True)
class SetsPage:
    sets: dict[str, str]  # setSpec -> setName
    resumption_token: str | None


def parse_sets(xml_text: str) -> SetsPage:
    root = ET.fromstring(xml_text)
    error = root.find("oai:error", NS)
    if error is not None:
        raise OaiError(f"OAI-PMH error {error.get('code', '')}: {error.text}")
    container = root.find("oai:ListSets", NS)
    if container is None:
        raise OaiError("Response has no ListSets element.")
    sets = {
        s.findtext("oai:setSpec", default="", namespaces=NS): s.findtext("oai:setName", default="", namespaces=NS)
        for s in container.findall("oai:set", NS)
    }
    token_el = container.find("oai:resumptionToken", NS)
    token = (token_el.text or "").strip() if token_el is not None else ""
    return SetsPage(sets, token or None)


def set_handle(spec: str) -> str | None:
    """'col_20.500.12185_7' -> '20.500.12185/7' (communities and collections have handles too)."""
    parts = spec.split("_")
    if len(parts) == 3 and parts[0] in {"com", "col"}:
        return f"{parts[1]}/{parts[2]}"
    return None
