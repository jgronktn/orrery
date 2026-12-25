"""Read an assembly drawing kept as a slide file (.pptx): its parts list and text,
and whether that parts list agrees with the BOM.

A .pptx is a zip of XML, and only its text and tables matter here, so the standard
library is enough."""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree

from . import rules
from .store import Records

_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_MAX_XML = 20_000_000  # a slide's text is far smaller; refuse to unpack a bomb


@dataclass
class Drawing:
    tables: list[list[list[str]]]  # table → row → cell text
    text: list[str]  # paragraphs outside the tables


@dataclass
class PartsListRow:
    item: str
    part_number: str
    description: str
    qty: str


def _text(node: ElementTree.Element) -> str:
    lines = ["".join(t.text or "" for t in p.iter(f"{_A}t")) for p in node.iter(f"{_A}p")]
    return " ".join(line.strip() for line in lines if line.strip())


def read(path: Path) -> Drawing:
    tables: list[list[list[str]]] = []
    text: list[str] = []
    with zipfile.ZipFile(path) as z:
        slides = [i for i in z.infolist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", i.filename)]
        for info in sorted(slides, key=lambda i: int(re.findall(r"\d+", i.filename)[-1])):
            if info.file_size > _MAX_XML:
                raise ValueError(f"{path.name}: a slide is too large to read")
            root = ElementTree.fromstring(z.read(info))
            in_tables: set[ElementTree.Element] = set()
            for tbl in root.iter(f"{_A}tbl"):
                tables.append([[_text(c) for c in row.iter(f"{_A}tc")] for row in tbl.iter(f"{_A}tr")])
                in_tables.update(tbl.iter(f"{_A}p"))
            for p in root.iter(f"{_A}p"):
                line = "".join(t.text or "" for t in p.iter(f"{_A}t")).strip()
                if line and p not in in_tables:
                    text.append(line)
    return Drawing(tables=tables, text=text)


def _column(header: list[str], *starts: str) -> int | None:
    for i, cell in enumerate(header):
        if re.sub(r"[^a-z]", "", cell.lower()).startswith(starts):
            return i
    return None


def parts_lists(drawing: Drawing) -> list[list[PartsListRow]]:
    """Each table that is a parts list: it has a part number and a quantity column.
    The heading may be on any row, and sits at the bottom on some drawings."""
    found: list[list[PartsListRow]] = []
    for table in drawing.tables:
        for i, header in enumerate(table):
            number = _column(header, "partn", "pn", "partno")
            qty = _column(header, "qty", "quantity")
            if number is None or qty is None:
                continue
            item = _column(header, "item", "no", "balloon", "ref")
            desc = _column(header, "desc", "name", "title")

            def cell(row: list[str], c: int | None) -> str:
                return row[c].strip() if c is not None and c < len(row) else ""

            rows = [
                PartsListRow(cell(r, item), cell(r, number), cell(r, desc), cell(r, qty))
                for j, r in enumerate(table) if j != i
            ]
            rows = [r for r in rows if r.part_number or r.description]
            if rows:
                found.append(rows)
            break
    return found


def is_tools_list(rows: list[PartsListRow]) -> bool:
    """Drawings list fixtures separately; those rows are not part of the BOM."""
    numbers = [r.part_number for r in rows if rules.is_part_number(r.part_number)]
    return bool(numbers) and all(n.startswith("900") for n in numbers)


@dataclass
class DrawnBom:
    """A drawing's parts lists as BOM lines."""

    found: bool = False  # it has a parts list at all
    lines: list[dict] = field(default_factory=list)  # item, child, qty, unit, description
    tools: int = 0  # fixtures listed among the parts: never on a product BOM
    unnumbered: list[PartsListRow] = field(default_factory=list)


def drawn_bom(path: Path, parent: str) -> DrawnBom:
    stat = path.stat()
    return _drawn_bom(path, parent, stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=256)
def _drawn_bom(path: Path, parent: str, _mtime: int, _size: int) -> DrawnBom:
    out = DrawnBom()
    for rows in parts_lists(read(path)):
        if is_tools_list(rows):
            continue
        out.found = True
        for r in rows:
            if not rules.is_part_number(r.part_number):
                out.unnumbered.append(r)
            elif rules.class_of(r.part_number) == "900" and rules.class_of(parent) != "900":
                out.tools += 1
            else:
                qty, unit = rules.split_qty(r.qty)
                out.lines.append({"item": r.item, "child": r.part_number, "qty": qty, "unit": unit,
                                  "description": r.description})
    return out


@dataclass
class DrawingCheck:
    path: str
    rev: str
    differences: list[str] = field(default_factory=list)  # parts, items or quantities
    renamed: list[str] = field(default_factory=list)  # same part, other wording
    unnumbered: list[str] = field(default_factory=list)  # listed without a part number
    problem: str = ""  # why it couldn't be compared


def _amount(line: dict) -> str:
    qty = line["qty"]
    try:
        qty = f"{float(qty):g}"
    except ValueError:
        pass
    return f"{qty} {line['unit']}".strip() or "none"


def compare(rec: Records, parent: str) -> DrawingCheck | None:
    """The current drawing's parts list against the BOM, or None with no drawing."""
    drawing = rec.drawing_of(parent)
    if drawing is None:
        return None
    check = DrawingCheck(path=drawing.path, rev=drawing.rev or "")
    try:
        drawn = drawn_bom(rec.root / drawing.path, parent)
    except Exception as exc:  # noqa: BLE001 - any unreadable file is the same news
        check.problem = f"couldn't read the drawing ({exc})"
        return check
    lines = rec.lines_of(parent)
    if not drawn.found:
        # A modification drawing names what it's made from in its notes instead.
        if rules.class_of(parent) != "400":
            check.problem = "found no parts list in the drawing"
        return check

    on_bom = {line["child"]: line for line in lines}
    on_drawing = {line["child"]: line for line in drawn.lines}
    for number, d in on_drawing.items():
        name = rec.by_number.get(number, {}).get("description", "")
        if d["description"] and d["description"].lower() != name.lower():
            check.renamed.append(f"{number} is '{d['description']}' on the drawing, '{name or 'unknown'}' here")
        b = on_bom.get(number)
        if b is None:
            continue
        if _amount(b).lower() != _amount(d).lower():
            check.differences.append(f"{number}: quantity {_amount(d)} on the drawing, {_amount(b)} in the BOM")
        if b["item"] and d["item"] and b["item"] != d["item"]:
            check.differences.append(f"{number}: item {d['item']} on the drawing, {b['item']} in the BOM")
    extra = [d for n, d in on_drawing.items() if n not in on_bom]
    lacking = {n: b for n, b in on_bom.items() if n not in on_drawing}
    for d in extra:
        same_item = next((n for n, b in lacking.items() if b["item"] and b["item"] == d["item"]), None)
        if same_item:
            lacking.pop(same_item)
            check.differences.append(f"item {d['item']} is {d['child']} on the drawing, {same_item} in the BOM")
        else:
            check.differences.append(f"{d['child']} is on the drawing but not in the BOM")
    check.differences += [f"{n} is in the BOM but not on the drawing" for n in lacking]
    check.unnumbered = [
        f"'{r.description or r.part_number}' (item {r.item or '?'})" for r in drawn.unnumbered
    ]
    return check
