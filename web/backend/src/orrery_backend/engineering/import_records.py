"""Set up the registers from the parts master workbook and the assembly drawings.

    python -m orrery_backend.engineering.import_records            # show what it would do
    python -m orrery_backend.engineering.import_records --apply    # save the registers
    ... --apply --replace                                          # over existing ones

Reads the newest REG-SYS-001_parts-master*.xlsx in engineering/00_index/ (or
--workbook), and the parts list in each assembly's drawing. Writes only the register
files in engineering/00_index/, as one commit. The part folders are never touched.
Once saved, the registers are the master and the engineering agent keeps them: running
this again would undo every change made since, so that takes --replace.
"""
from __future__ import annotations

import argparse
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


def _shown(item: str, number: str, qty: str, name: str) -> str:
    return f"    {item or '-':>3}  {number}  {qty or 'no qty':<7} {name}"


def _add_boms(imp: Import) -> None:
    rec = imp.records
    for part in rec.parts:
        number = part["part_number"]
        if not rules.has_bom(part) or (drawing := rec.drawing_of(number)) is None:
            continue
        try:
            drawn = drawings.drawn_bom(rec.root / drawing.path, number)
        except Exception as exc:  # noqa: BLE001 - report it and carry on with the rest
            imp.problems.append(f"{number}: couldn't read the drawing {drawing.name} ({exc})")
            continue
        if not drawn.found:
            # A modified part's one line, what it's made from, comes from the parts master.
            if part["make_buy"] != "Modify":
                imp.problems.append(f"{number}: found no parts list in the drawing {drawing.name}")
            continue
        for r in drawn.unnumbered:
            imp.problems.append(f"{number}, drawing item {r.item or '?'}: '{r.part_number or 'no number'}' "
                                f"({r.description}) isn't a part number; left out")
        shown = []
        for d in drawn.lines:
            child = rec.by_number.get(d["child"])
            name, note = child["description"] if child else d["description"], ""
            if child is None:
                imp.problems.append(f"{number}, drawing item {d['item'] or '?'}: {d['child']} "
                                    f"({d['description']}) isn't in the parts master")
            elif d["description"] and d["description"].lower() != name.lower():
                imp.renamed += 1
                name += f"   <> drawing says '{d['description']}'"
                note = f"{store.DRAWING_SAYS} '{d['description']}'"  # kept, so the agent can raise it
            rec.bom.append({"parent": number, "item": d["item"], "child": d["child"],
                            "qty": d["qty"], "unit": d["unit"], "notes": note})
            shown.append(_shown(d["item"], d["child"], f"{d['qty']} {d['unit']}".strip(), name))
        imp.boms.append(f"  {number} {part['description']}: {len(shown)} line(s) from {drawing.name}"
                        + (f"; {drawn.tools} tool(s) left out" if drawn.tools else ""))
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


def save(imp: Import) -> list[str]:
    """Write the registers and commit them together. The workbook has nothing to say about
    documents, so registers of those are kept, nor about builds, so theirs aren't touched."""
    from ..commit_path import catalog_files
    from ..db import SessionLocal

    written: list[str] = []
    with filestore.write_lock():
        for register in REGISTERS:
            rel = store.register_path(register)
            path = imp.records.root / rel
            if not rel.startswith(f"{INDEX_DIR}/") or (register.startswith("document") and path.exists()):
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(store.as_csv(register, getattr(imp.records, register)), encoding="utf-8")
            written.append(rel)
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
    ap.add_argument("--replace", action="store_true",
                    help="save over registers that are already in use, losing every change made since")
    args = ap.parse_args()

    root = filestore.FILES_ROOT
    if args.apply and store.exists(root) and not args.replace:
        sys.exit("The registers are already in use, and the engineering agent keeps them now. Saving again "
                 "would undo every change made since they were imported. Add --replace if you mean that.")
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
