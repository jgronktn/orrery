"""Numbering, revisions, and what may go on a BOM. Pure functions, no files."""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class PartClass:
    code: str
    name: str
    folder: str  # under engineering/01_parts/


CLASSES: dict[str, PartClass] = {
    c.code: c
    for c in (
        PartClass("100", "Finished items", "100_top_assemblies"),
        PartClass("200", "Subassemblies", "200_subassemblies"),
        PartClass("300", "Circuit boards", "300_pcba"),
        PartClass("400", "Custom parts", "400_custom_parts"),
        PartClass("500", "Purchased parts and materials", "500_purchased"),
        PartClass("700", "Labels and packaging", "700_labels"),
        PartClass("800", "Product software", "800_software"),
        PartClass("900", "Fixtures and tools", "900_fixtures"),
    )
}
STATUSES = ("Prototype", "Released", "Obsolete")
MAKE_BUY = ("Make", "Buy", "Modify")

_NUMBER = re.compile(r"([1-9]00)-(\d{5})")
_REV = re.compile(r"X(\d+)|([A-Z])")
_VERSION = re.compile(r"v?(\d+(?:\.\d+)+)")


def class_of(part_number: str) -> str:
    return part_number[:3]


def is_part_number(text: str) -> bool:
    m = _NUMBER.fullmatch(text or "")
    return bool(m) and m[1] in CLASSES and int(m[2]) > 0


def numbers_in(text: str | None) -> list[str]:
    """Every part number mentioned in free text."""
    return [m[0] for m in re.finditer(r"(?<!\d)[1-9]00-\d{5}(?!\d)", text or "")]


def next_number(part_class: str, taken: Iterable[str]) -> str:
    """One past the highest ever used, never a count: gaps are not refilled.
    `taken` must include the part folders, not just the register's rows."""
    if part_class not in CLASSES:
        raise ValueError(f"no class {part_class!r}; classes are {', '.join(CLASSES)}")
    used = [int(n[4:]) for n in taken if is_part_number(n) and class_of(n) == part_class]
    return f"{part_class}-{max(used, default=0) + 1:05d}"


def rev_key(rev: str) -> tuple | None:
    """Sorts X0 < X1 < … < A < B; software versions among themselves. None if
    it isn't a revision."""
    if m := _REV.fullmatch(rev or ""):
        return (0, int(m[1])) if m[1] else (1, ord(m[2]))
    if m := _VERSION.fullmatch(rev or ""):
        return (2, *(int(n) for n in m[1].split(".")))
    return None


def is_first_rev(rev: str) -> bool:
    return rev in ("", "X0")


def next_rev(rev: str) -> str:
    """X0 → X1, A → B. A part with no rev recorded starts at X0."""
    if not rev:
        return "X0"
    m = _REV.fullmatch(rev)
    if not m or rev == "Z":
        raise ValueError(f"can't work out the rev after '{rev}'")
    return f"X{int(m[1]) + 1}" if m[1] else chr(ord(m[2]) + 1)


def design_rev(rev: str) -> str:
    """The design rev inside a print iteration: X1.2 → X1. Others are unchanged."""
    return rev.split(".")[0] if re.fullmatch(r"(X\d+|[A-Z])\.\d+", rev or "") else rev


def split_qty(text: str) -> tuple[str, str]:
    """"300 mm" → ("300", "mm"); "AR" and "2" have no unit."""
    text = text.strip()
    m = re.fullmatch(r"([\d.]+)\s*(mm|cm|m|in|ft|ml|l|g|kg|oz|lb|ea)\.?", text, re.I)
    if m:
        return m[1], "" if m[2].lower() == "ea" else m[2]
    return ("AR" if text.upper() == "AR" else text), ""


def is_qty(text: str) -> bool:
    return text == "AR" or bool(re.fullmatch(r"\d+(\.\d+)?|\.\d+", text) and float(text) > 0)


def has_bom(part: dict) -> bool:
    """May this part be the parent of a BOM line?"""
    cls = class_of(part["part_number"])
    return cls in ("100", "200", "300", "900") or (cls == "400" and part["make_buy"] == "Modify")


def bom_line_problem(parent: dict, child: dict) -> str | None:
    """Why this child can't go under this parent, or None if it can."""
    p, c = parent["part_number"], child["part_number"]
    if p == c:
        return "a part can't contain itself"
    if not has_bom(parent):
        return f"{p} can't have a BOM (only assemblies, boards, fixtures and modified parts can)"
    if class_of(c) == "900" and class_of(p) != "900":
        return f"{c} is a fixture or tool, which never goes on a product BOM"
    if class_of(c) == "800" and class_of(p) == "900":
        return f"{c} is product software, which never goes on a fixture BOM"
    return None


def find_cycle(lines: Iterable[tuple[str, str]]) -> list[str] | None:
    """A chain of (parent, child) lines that loops back on itself, if any."""
    children: dict[str, list[str]] = {}
    for parent, child in lines:
        children.setdefault(parent, []).append(child)
    finished: set[str] = set()

    def walk(node: str, trail: list[str]) -> list[str] | None:
        if node in trail:
            return [*trail[trail.index(node):], node]
        if node in finished:
            return None
        for child in children.get(node, []):
            if loop := walk(child, [*trail, node]):
                return loop
        finished.add(node)
        return None

    for start in list(children):
        if loop := walk(start, []):
            return loop
    return None
