"""Set up the registers from the parts master workbook and the assembly drawings.

    python -m orrery_backend.engineering.import_records            # show what it would do
    python -m orrery_backend.engineering.import_records --apply    # save the registers

Reads the newest REG-SYS-001_parts-master*.xlsx in engineering/00_index/ (or
--workbook), and the parts list in each assembly's drawing. Writes only the register
files in engineering/00_index/, as one commit. The part folders are never touched.
Safe to run again after the workbook changes: until the agent keeps the registers,
the workbook is the master.
"""
from __future__ import annotations

import argparse
import csv
import io
import re
import sys
import warnings
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import openpyxl

from orrery_lib import filestore
from orrery_lib.records import drawings, rules, store
from orrery_lib.records.audit import audit
from orrery_lib.records.store import INDEX_DIR, REGISTERS, Records

WORKBOOK = "REG-SYS-001_parts-master*.xlsx"

# Sheet → (register, {workbook heading: our column}).
_SHEETS: dict[str, tuple[str, dict[str, str]]] = {
    "Parts": ("parts", {
        "Part number": "part_number", "Description": "description", "Rev": "rev",
        "Print iteration": "print_iteration", "Make/buy": "make_buy", "Status": "status",
        "Material or spec": "material_spec", "Manufacturer": "manufacturer",
        "Manufacturer part number": "manufacturer_pn", "Folder": "folder", "Notes": "notes"}),
    # The workbook's "Unit price" holds the price of the whole pack ("At quantity").
    "Sources": ("sources", {
        "Part number": "part_number", "Supplier": "supplier",
        "Supplier's order number": "supplier_order_number", "Link": "link",
        "Unit price": "pack_price", "At quantity": "pack_qty", "Minimum order": "minimum_order",
        "Lead time": "lead_time", "Preferred": "preferred", "Last checked": "last_checked"}),
    "Rev history": ("history", {
        "Date": "date", "Part number": "part_number", "From rev": "from_rev", "To rev": "to_rev",
        "What changed": "what_changed", "Why": "why", "First build used": "first_build_used"}),
}


@dataclass
class Import:
    records: Records
    problems: list[str] = field(default_factory=list)  # needs a person
    boms: list[str] = field(default_factory=list)  # each BOM's source, then its lines
    renamed: int = 0  # lines the drawing names differently from the parts master


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return re.sub(r"\s+", " ", str(value)).strip()


def _read_workbook(path: Path) -> dict[str, list[dict]]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # openpyxl warns about dropdown lists it won't keep
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    tables: dict[str, list[dict]] = {}
    for sheet, (register, headings) in _SHEETS.items():
        if sheet not in wb.sheetnames:
            raise SystemExit(f"{path.name} has no '{sheet}' sheet")
        rows = wb[sheet].iter_rows(values_only=True)
        header = [_cell(h) for h in next(rows, ())]
        missing = [h for h in headings if h not in header]
        if missing:
            raise SystemExit(f"{path.name}, sheet '{sheet}': no column {', '.join(missing)}")
        at = {ours: header.index(theirs) for theirs, ours in headings.items()}
        out = []
        for row in rows:
            values = {c: "" for c in REGISTERS[register][1]}
            values |= {c: _cell(row[i]) if i < len(row) else "" for c, i in at.items()}
            if values["part_number"]:
                out.append(values)
        tables[register] = out
    wb.close()
    for s in tables["sources"]:
        try:
            s["unit_price"] = _cell(float(s["pack_price"]) / float(s["pack_qty"]))
        except (ValueError, ZeroDivisionError):
            s["unit_price"] = ""
    return tables


def _split_qty(text: str) -> tuple[str, str]:
    """"300 mm" → ("300", "mm"); "AR" and "2" as they are."""
    m = re.fullmatch(r"([\d.]+)\s*(mm|cm|m|in|ft|ml|g|oz)\.?", text.strip(), re.I)
    return (m[1], m[2]) if m else (text.strip().upper() if text.strip().lower() == "ar" else text.strip(), "")


def _shown(item: str, number: str, qty: str, name: str) -> str:
    return f"    {item or '-':>3}  {number}  {qty or 'no qty':<7} {name}"


def _drawing_of(rec: Records, number: str) -> str | None:
    """The part's current drawing: its highest rev outside archive/. A corrected drawing
    uploaded under the same name is kept as a second copy, so the newest one wins."""
    files = [f for f in rec.files(number) if f.ext == "pptx" and not f.archived and f.number == number]
    newest = max(files, key=lambda f: (rules.rev_key(f.rev or "X0") or (0, 0),
                                       (rec.root / f.path).stat().st_mtime), default=None)
    return newest.path if newest else None


def _add_boms(imp: Import) -> None:
    rec = imp.records
    for part in rec.parts:
        number = part["part_number"]
        if not rules.has_bom(part) or (path := _drawing_of(rec, number)) is None:
            continue
        source = path.rsplit("/", 1)[-1]
        try:
            lists = drawings.parts_lists(drawings.read(rec.root / path))
        except Exception as exc:  # noqa: BLE001 - report it and carry on with the rest
            imp.problems.append(f"{number}: couldn't read the drawing {source} ({exc})")
            continue
        rows = [r for rows in lists if not drawings.is_tools_list(rows) for r in rows]
        if not rows and part["make_buy"] == "Modify":
            continue  # its one line, what it's made from, comes from the parts master
        if not rows:
            imp.problems.append(f"{number}: found no parts list in the drawing {source}")
            continue
        shown, tools = [], 0
        for r in rows:
            child = rec.by_number.get(r.part_number)
            where = f"{number}, drawing item {r.item or '?'}"
            if not rules.is_part_number(r.part_number):
                imp.problems.append(
                    f"{where}: '{r.part_number or 'no number'}' ({r.description}) isn't a part number; left out")
                continue
            if rules.class_of(r.part_number) == "900" and rules.class_of(number) != "900":
                tools += 1  # shown on the drawing, but never on a product BOM
                continue
            name, note = child["description"] if child else r.description, ""
            if child is None:
                imp.problems.append(f"{where}: {r.part_number} ({r.description}) isn't in the parts master")
            elif r.description and r.description.lower() != name.lower():
                imp.renamed += 1
                name += f"   <> drawing says '{r.description}'"
                note = f"Drawing says '{r.description}'"  # kept, so the agent can raise it
            qty, unit = _split_qty(r.qty)
            rec.bom.append({"parent": number, "item": r.item, "child": r.part_number,
                            "qty": qty, "unit": unit, "notes": note})
            shown.append(_shown(r.item, r.part_number, f"{qty} {unit}".strip(), name))
        imp.boms.append(f"  {number} {part['description']}: {len(shown)} line(s) from {source}"
                        + (f"; {tools} tool(s) left out" if tools else ""))
        imp.boms += shown


def _add_made_from(imp: Import) -> None:
    """A modified part names the stock it's made from in its material column."""
    rec = imp.records
    for part in rec.parts:
        stock = part["material_spec"]
        if part["make_buy"] != "Modify" or not rules.is_part_number(stock):
            continue
        if not any(line["child"] == stock for line in rec.lines_of(part["part_number"])):
            rec.bom.append({"parent": part["part_number"], "item": "", "child": stock,
                            "qty": "", "unit": "", "notes": "Made from"})
            imp.boms.append(f"  {part['part_number']} {part['description']}: made from {stock}")


def build(root: Path, workbook: Path) -> Import:
    imp = Import(Records(root=root, bom=[], documents=[], **_read_workbook(workbook)))
    _add_boms(imp)
    _add_made_from(imp)
    return imp


def _as_csv(columns: tuple[str, ...], rows: list[dict]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def save(imp: Import) -> list[str]:
    """Write the registers and commit them together. An existing document register is
    kept: the workbook has nothing to say about documents."""
    from ..commit_path import catalog_files
    from ..db import SessionLocal

    written: list[str] = []
    for key, (filename, columns) in REGISTERS.items():
        path = imp.records.root / INDEX_DIR / filename
        if key == "documents" and path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_as_csv(columns, getattr(imp.records, key)), encoding="utf-8")
        written.append(f"{INDEX_DIR}/{filename}")
    filestore.git_commit(written, "records: import the registers from the parts master workbook")
    db = SessionLocal()
    try:
        catalog_files(db, written, function="engr", source="import")
    finally:
        db.close()
    return written


def report(imp: Import, workbook: Path) -> str:
    rec = imp.records
    per_class = Counter(rules.class_of(p["part_number"]) for p in rec.parts)
    problems = list(imp.problems)
    if imp.renamed:
        problems.append(f"{imp.renamed} BOM line(s) marked <> have another name on the drawing: "
                        "check each is the same part")
    lines = [
        f"Workbook: {workbook.name}",
        f"Parts: {len(rec.parts)} (" + ", ".join(f"{c}: {n}" for c, n in sorted(per_class.items())) + ")",
        f"Sources: {len(rec.sources)}   Rev history rows: {len(rec.history)}   BOM lines: {len(rec.bom)}",
        "", "BOMs",
        *(imp.boms or ["  none found"]),
        "", f"Needs your attention ({len(problems)})",
        *(f"  - {p}" for p in problems or ["nothing"]),
    ]
    findings = audit(rec)
    for severity, title in (("error", "Errors"), ("warning", "Warnings"), ("info", "For information")):
        mine = [f for f in findings if f.severity == severity]
        lines += ["", f"{title} ({len(mine)})", *(f"  {f.check}  {f.message}" for f in mine)]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Set up the part registers from the workbook and drawings.")
    ap.add_argument("--workbook", type=Path, help="default: the newest one in engineering/00_index/")
    ap.add_argument("--apply", action="store_true", help="save the registers (otherwise only report)")
    args = ap.parse_args()

    root = filestore.FILES_ROOT
    workbook = args.workbook or max(
        (root / INDEX_DIR).glob(WORKBOOK), key=lambda p: p.stat().st_mtime, default=None
    )
    if workbook is None or not workbook.is_file():
        sys.exit(f"No parts master workbook found in {INDEX_DIR}/. Upload it there first.")
    imp = build(root, workbook)
    print(report(imp, workbook))
    if args.apply:
        print("\nSaved:\n" + "\n".join(f"  {p}" for p in save(imp)))
    else:
        print("\nNothing was saved. Run it again with --apply to save the registers.")


if __name__ == "__main__":
    main()
