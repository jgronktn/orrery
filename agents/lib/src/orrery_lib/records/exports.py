"""One Excel copy of the registers, for people. Rebuilt after every change; the CSV
files are the record."""
from __future__ import annotations

import io
from datetime import date

from . import store
from .store import EXPORTS_DIR, Records

WORKBOOK = f"{EXPORTS_DIR}/engineering-records.xlsx"
_NOTICE = ("Made by Orrery from the registers on {day}. Changes made here are not kept: "
           "ask the engineering agent to change the records.")
_WIDE = {"description", "title", "what_changed", "why", "notes", "material_spec", "link", "location"}


def _sheets(rec: Records) -> list[tuple[str, list[str], list[list[str]]]]:
    def plain(register: str) -> tuple[list[str], list[list[str]]]:
        columns = [c for c in store.REGISTERS[register][1]]
        return columns, [[row[c] for c in columns] for row in getattr(rec, register)]

    tops = [p["part_number"] for p in rec.parts if rec.lines_of(p["part_number"]) and not rec.used_in(p["part_number"])]
    boms = [[top, str(r["level"]), r["item"], r["part_number"], r["description"], r["rev"], r["qty"], r["unit"], r["notes"]]
            for top in tops for r in rec.tree(top)]
    return [
        ("Parts", *plain("parts")), ("Suppliers", *plain("sources")),
        ("BOMs", ["top_item", "level", "item", "part_number", "description", "rev", "qty", "unit", "notes"], boms),
        ("Rev history", *plain("history")), ("Documents", *plain("documents")),
        ("Document history", *plain("document_history")),
    ]


def _cell(value: str) -> str | int | float:
    """Quantities and prices as numbers, so they add up. A part number never looks
    like one, and anything Excel would run as a formula is kept as text."""
    if value and value.replace(".", "", 1).isdigit() and not (len(value) > 1 and value[0] == "0" and value[1] != "."):
        return float(value) if "." in value else int(value)
    return value


def workbook(rec: Records, today: date) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, columns, rows in _sheets(rec):
        ws = wb.create_sheet(title)
        ws["A1"] = _NOTICE.format(day=today.isoformat())
        ws["A1"].font = Font(name="Arial", size=9, italic=True)
        for c, name in enumerate(columns, 1):
            head = ws.cell(2, c, name.replace("_", " ").capitalize())
            head.font = Font(name="Arial", size=10, bold=True)
            head.fill = PatternFill("solid", fgColor="E7E9EE")
            longest = max([len(name), *(len(r[c - 1]) for r in rows)])
            ws.column_dimensions[get_column_letter(c)].width = min(longest + 2, 60 if name in _WIDE else 28)
        numeric = {c for c, name in enumerate(columns) if name in
                   ("qty", "level", "item", "pack_price", "pack_qty", "unit_price", "minimum_order")}
        for r, row in enumerate(rows, 3):
            for c, value in enumerate(row):
                cell = ws.cell(r, c + 1, _cell(value) if c in numeric else value)
                if isinstance(value, str) and value.startswith("="):
                    cell.data_type = "s"
                cell.font = Font(name="Arial", size=10)
                cell.alignment = Alignment(vertical="top", wrap_text=columns[c] in _WIDE)
        ws.freeze_panes = "A3"
        ws.auto_filter.ref = f"A2:{get_column_letter(len(columns))}{max(2, len(rows) + 2)}"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
