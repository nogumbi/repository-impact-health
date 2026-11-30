"""South Africa's eleven official written languages and how records name them.

Codes and names follow the table on https://sadilar.org/metadata-procedures/
(ISO 639-1 and ISO 639-2). Records also use ISO 639-3 codes and spelling
variants, which are mapped here.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Language:
    code: str  # ISO 639-1 where one exists, else ISO 639-2
    name: str
    aliases: tuple[str, ...]


LANGUAGES: tuple[Language, ...] = (
    Language("af", "Afrikaans", ("afr",)),
    Language("en", "English", ("eng", "english (south africa)", "south african english")),
    Language("nr", "isiNdebele", ("nbl", "ndebele", "south ndebele", "southern ndebele")),
    Language("xh", "isiXhosa", ("xho", "xhosa")),
    Language("zu", "isiZulu", ("zul", "zulu")),
    Language("nso", "Sesotho sa Leboa", ("sepedi", "pedi", "northern sotho", "sesotho sa leboa (sepedi)")),
    Language("st", "Sesotho", ("sot", "southern sotho", "sotho")),
    Language("tn", "Setswana", ("tsn", "tswana")),
    Language("ss", "Siswati", ("ssw", "swati", "siswati", "swazi")),
    Language("ve", "Tshivenda", ("ven", "venda", "tshivenda")),
    Language("ts", "Xitsonga", ("tso", "tsonga")),
)

BY_CODE = {lang.code: lang for lang in LANGUAGES}


def _key(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(plain.casefold().replace("_", " ").split())


_LOOKUP: dict[str, str] = {}
for _lang in LANGUAGES:
    for _alias in (_lang.code, _lang.name, *_lang.aliases):
        _LOOKUP[_key(_alias)] = _lang.code


def to_code(value: str) -> str | None:
    """Map an ISO 639-1/2/3 code or a language name to an official language code."""
    key = _key(value)
    if key in _LOOKUP:
        return _LOOKUP[key]
    # "en_US" style tags
    head = key.split(" ")[0].split("-")[0]
    return _LOOKUP.get(head) if len(head) in (2, 3) else None
