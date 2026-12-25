"""Read an assembly drawing kept as a slide file (.pptx): its parts list and text.

A .pptx is a zip of XML, and only its text and tables matter here, so the standard
library is enough."""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from . import rules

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
