"""The component lists of our circuit boards (`<part>_<rev>_bom-….csv` in the board's
folder). The chips, regulators and connectors we already use are listed here, not in
the parts master, so a search for parts to reuse has to look here too.

These lists come from the board design tool; they are read, never edited."""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass

from .store import Records

# Our name → the column headings board tools use for it, compared letters-only.
_HEADINGS = {
    "refs": ("designator", "designators", "reference", "references", "refdes", "ref"),
    "value": ("comment", "value", "description", "name"),
    "footprint": ("footprint", "package"),
    "mpn": ("mpn", "manufacturerpart", "manufacturerpartnumber", "mfrpart", "mfrpartnumber",
            "partnumber", "mfgpart", "mfrpn"),
    "manufacturer": ("manufacturer", "mfr", "mfg"),
    "supplier_number": ("jlcpcbpart", "lcscpart", "lcsc", "lcscpartnumber", "jlcpcbpartnumber",
                        "supplierpart", "digikeypartnumber"),
    "qty": ("quantity", "qty"),
}


@dataclass(frozen=True)
class Component:
    board: str  # the board's part number
    board_rev: str
    refs: str
    value: str
    footprint: str
    manufacturer: str
    mpn: str
    supplier_number: str
    qty: str
    source: str  # the list it came from


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


def _columns(header: list[str]) -> dict[str, int]:
    names = [_letters(h) for h in header]
    found: dict[str, int] = {}
    for key, headings in _HEADINGS.items():
        for heading in headings:  # in order of preference
            if heading in names:
                found[key] = names.index(heading)
                break
    return found


def components(rec: Records) -> list[Component]:
    """Every component on the current lists of every board."""
    out: list[Component] = []
    for number in sorted(n for n in rec.taken if n[:3] in ("300", "900")):
        for f in rec.files(number):
            if f.archived or f.ext != "csv" or not f.label.lower().startswith("bom"):
                continue
            with (rec.root / f.path).open(encoding="utf-8-sig", errors="replace", newline="") as fh:
                rows = [r for r in csv.reader(fh) if any(c.strip() for c in r)]
            if not rows:
                continue
            cols = _columns(rows[0])
            if "refs" not in cols:
                continue

            def cell(row: list[str], key: str) -> str:
                i = cols.get(key)
                return row[i].strip() if i is not None and i < len(row) else ""

            for row in rows[1:]:
                refs = cell(row, "refs")
                out.append(Component(
                    board=number, board_rev=f.rev or "", refs=refs, value=cell(row, "value"),
                    footprint=cell(row, "footprint"), manufacturer=cell(row, "manufacturer"),
                    mpn=cell(row, "mpn"), supplier_number=cell(row, "supplier_number"),
                    qty=cell(row, "qty") or str(len([r for r in re.split(r"[,\s]+", refs) if r])),
                    source=f.path,
                ))
    return out

