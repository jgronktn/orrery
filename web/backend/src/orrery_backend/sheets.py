"""Rows of a spreadsheet or CSV file, for the file viewer's tables."""
from __future__ import annotations

import csv
from collections.abc import Iterable
from datetime import datetime
from itertools import islice
from pathlib import Path

import openpyxl

from .schemas import SheetOut

EXTENSIONS = {"csv", "xlsx", "xlsm"}
_MAX_BYTES = 15 * 1024 * 1024
_MAX_ROWS = 500
_MAX_COLUMNS = 60


def read(path: Path) -> list[SheetOut]:
    """Its visible sheets (a CSV is one), or none if it's too large or can't be read."""
    if path.stat().st_size > _MAX_BYTES:
        return []
    try:
        if path.suffix.lower() == ".csv":
            with path.open(encoding="utf-8-sig", errors="replace", newline="") as f:
                return [_sheet("", csv.reader(f))]
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            return [_sheet(w.title, w.iter_rows(values_only=True, max_col=_MAX_COLUMNS))
                    for w in book.worksheets if w.sheet_state == "visible"]
        finally:
            book.close()
    except Exception:  # noqa: BLE001 - damaged or not what its name says: no preview
        return []


def _sheet(name: str, source: Iterable[Iterable[object]]) -> SheetOut:
    rows = [[_text(c) for c in islice(r, _MAX_COLUMNS)] for r in islice(source, _MAX_ROWS + 1)]
    more = len(rows) > _MAX_ROWS
    rows = [r for r in rows[:_MAX_ROWS] if any(r)]
    width = max((i + 1 for r in rows for i, c in enumerate(r) if c), default=0)
    return SheetOut(name=name, rows=[(r + [""] * width)[:width] for r in rows], more=more)


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return str(int(value) if value.is_integer() else round(value, 6))
    if isinstance(value, datetime) and not (value.hour or value.minute or value.second):
        return value.date().isoformat()
    return str(value)
