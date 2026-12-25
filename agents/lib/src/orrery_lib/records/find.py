"""Search for a part to reuse, by number, keyword or characteristics.

Used by both the agent and the search field, so they give the same answers. Ranks by
how many of the words match rather than requiring all of them: a search for "flat head
screw M3 20 mm" should still show the M3 x 18."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from . import rules
from .boards import Component, components
from .store import Records

_UNITS = r"mm|cm|in|inch|ft|v|vac|vdc|a|ma|w|mw|kohm|mohm|ohm|k|uf|nf|pf|uh|nh|mah|awg|pos|ml|oz|hz|khz|mhz"
_IGNORED = {"a", "an", "and", "any", "for", "of", "or", "the", "to", "with", "x", "that", "is",
            "we", "have", "part", "parts", "long"}
# Field → how much a match there counts.
_PART_WEIGHTS = {"part_number": 6, "manufacturer_pn": 6, "description": 4, "material_spec": 3,
                 "manufacturer": 2, "notes": 1}
_BOARD_WEIGHTS = {"mpn": 6, "supplier_number": 6, "value": 4, "manufacturer": 2, "footprint": 1}


def words(text: str) -> list[str]:
    """Comparable words: "M2.5x17mm" and "M 2.5 x 17 mm" come out the same."""
    # Both code points of each sign: the Greek letter and the unit symbol.
    text = re.sub("[\u00b5\u03bc]", "u", re.sub("[\u03a9\u2126]", "ohm", text)).lower()
    text = re.sub(r"\bm\s+(?=\d)", "m", text)  # a metric thread
    text = re.sub(r"(?<=\d)\s*x\s*(?=\d)", " ", text)
    text = re.sub(rf"(\d)[\s-]+({_UNITS})\b", r"\1\2", text)
    found = re.findall(r"[a-z0-9][a-z0-9.\-]*[a-z0-9]|[a-z0-9]", text)
    return [w[:-1] if len(w) > 3 and w.isalpha() and w.endswith("s") and not w.endswith("ss") else w
            for w in found]


def _hit(term: str, text_words: list[str]) -> float:
    """1 for the same word, less for part of one. Sizes must match exactly:
    18mm is not 180mm."""
    if term in text_words:
        return 1.0
    if len(term) >= 3 and not re.fullmatch(rf"[\d.]+(?:{_UNITS})?", term):
        if any(term in w for w in text_words):
            return 0.6
    return 0.0


def _score(terms: list[str], fields: dict[str, str], weights: dict[str, int]) -> tuple[int, float]:
    """(how many of the terms were found, weighted score)."""
    in_field = {name: words(fields.get(name, "")) for name in weights}
    matched, score = 0, 0.0
    for t in terms:
        best = max(_hit(t, in_field[name]) * w for name, w in weights.items())
        matched += best > 0
        score += best
    return matched, score


@dataclass
class PartHit:
    part: dict
    matched: int
    of: int
    used_in: list[str]


@dataclass
class BoardHit:
    component: Component
    matched: int
    of: int


@dataclass
class Found:
    parts: list[PartHit]
    on_boards: list[BoardHit]


def search_terms(query: str) -> list[str]:
    return list(dict.fromkeys(w for w in words(query) if w not in _IGNORED))


def find(
    rec: Records,
    query: str = "",
    *,
    part_class: str | None = None,
    status: str | None = None,
    include_obsolete: bool = False,
    limit: int = 25,
) -> Found:
    """Best matches first; at least half the words must match. With no query, lists
    everything the filters allow. Obsolete parts are left out unless asked for.
    `limit` applies to each list."""
    terms = search_terms(query)
    needed = math.ceil(len(terms) / 2)

    parts: list[tuple[float, PartHit]] = []
    for p in rec.parts:
        if part_class and rules.class_of(p["part_number"]) != part_class:
            continue
        if status and p["status"] != status:
            continue
        if p["status"] == "Obsolete" and not include_obsolete and status != "Obsolete":
            continue
        matched, score = _score(terms, p, _PART_WEIGHTS)
        if matched < needed:
            continue
        used = sorted({line["parent"] for line in rec.used_in(p["part_number"])})
        # Between equal matches, a qualified part comes first.
        score += 0.5 if p["status"] == "Released" else 0.0
        parts.append((score, PartHit(part=p, matched=matched, of=len(terms), used_in=used)))
    parts.sort(key=lambda h: (-h[1].matched, -h[0], h[1].part["part_number"]))

    boards: list[tuple[float, BoardHit]] = []
    if terms and part_class in (None, "300") and status is None:
        for c in components(rec):
            matched, score = _score(terms, vars(c), _BOARD_WEIGHTS)
            if matched >= needed:
                boards.append((score, BoardHit(component=c, matched=matched, of=len(terms))))
        boards.sort(key=lambda h: (-h[1].matched, -h[0], h[1].component.board))

    return Found([h for _, h in parts[:limit]], [h for _, h in boards[:limit]])
