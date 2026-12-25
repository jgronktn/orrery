"""The files Orrery makes from the registers for every planned build and run: what a
build is made of, and what to buy and make for it. Made again whenever an approved
change affects them, so they're never edited."""
from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from datetime import date

import openpyxl

from . import units
from .exports import make_workbook
from .purchasing import Group, Item, Shopping, plans
from .store import BUILD_BOM, ENGINEERING, PURCHASING, README, RUNS_DIR, SHOPPING_LIST, Records
from .units import money, show

_MADE = "Made by Orrery from the engineering records. Changes made here are not kept: ask the engineering agent."
_BOM_COLUMNS = ["level", "item", "part_number", "rev", "description", "make_buy", "qty_per_unit", "unit",
                "total_needed", "notes"]
_KINDS = {"buy": "Buy", "make": "Make", "component": "Board component"}


def outdated(rec: Records, today: date) -> Iterator[tuple[str, bytes]]:
    """(path, contents) of each file that no longer says what the registers do. An
    unchanged one is left alone, so the store's history shows only real changes."""
    def differs(path: str, text: str) -> bool:
        full = rec.root / path
        return not full.is_file() or full.read_text(encoding="utf-8") != text

    for b in rec.builds:
        folder = f"{ENGINEERING}/{b['folder']}"
        texts = {README: _build_readme(rec, b)}
        if b["status"] == "Planned":
            texts[BUILD_BOM] = _csv(_BOM_COLUMNS, _bom_rows(rec, b))
        elif b["status"] != "Cancelled":
            continue
        for name, text in texts.items():
            if differs(f"{folder}/{name}", text):
                yield f"{folder}/{name}", text.encode()

    for g, s in plans(rec)[0]:
        table = _csv(*_purchasing(s))
        if differs(f"{g.folder}/{PURCHASING}", table):
            yield f"{g.folder}/{PURCHASING}", table.encode()
        book, there = shopping_workbook(rec, g, s, today), rec.root / g.folder / SHOPPING_LIST
        if not there.is_file() or _cells(there.read_bytes()) != _cells(book):
            yield f"{g.folder}/{SHOPPING_LIST}", book
    for folder, why in _no_longer_bought(rec):
        there = rec.root / folder / SHOPPING_LIST
        book = make_workbook([("Nothing to buy", ["reason"], [[why]])], f"{_MADE} {today.isoformat()}")
        if there.is_file() and _cells(there.read_bytes()) != _cells(book):
            yield f"{folder}/{SHOPPING_LIST}", book
            yield f"{folder}/{PURCHASING}", _csv(*_purchasing(Shopping([], [], {}, [], []))).encode()
    for run in _runs(rec):
        path, text = f"{RUNS_DIR}/{run}/{README}", _run_readme(rec, run)
        if differs(path, text):
            yield path, text.encode()


def _runs(rec: Records) -> list[str]:
    """Every run a build names, and any whose builds have all moved elsewhere."""
    base = rec.root / RUNS_DIR
    on_disk = sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []
    return list(dict.fromkeys([*(b["run"] for b in rec.builds if b["run"]), *on_disk]))


def _no_longer_bought(rec: Records) -> Iterator[tuple[str, str]]:
    """(folder, why) where a shopping list made earlier must not be bought from now."""
    for b in rec.builds:
        if b["run"]:
            yield f"{ENGINEERING}/{b['folder']}", f"{b['build_id']} is bought for with {b['run']}. Use that run's list."
        elif b["status"] == "Cancelled":
            yield f"{ENGINEERING}/{b['folder']}", f"{b['build_id']} is cancelled."
    for run in _runs(rec):
        if all(b["status"] == "Cancelled" for b in rec.builds if b["run"] == run):
            yield f"{RUNS_DIR}/{run}", f"Nothing is planned in {run} any more."


def _cells(book: bytes) -> dict[str, list]:
    """What a workbook says, but for the day it was made (the end of each sheet's first
    line). A date inside the file makes the bytes differ every time."""
    try:
        sheets = openpyxl.load_workbook(io.BytesIO(book), read_only=True)
    except Exception:  # noqa: BLE001 - damaged, so it's made again
        return {}
    out = {w.title: [list(r) for r in w.iter_rows(values_only=True)] for w in sheets}
    for rows in out.values():
        rows[0][0] = str(rows[0][0])[:-len("2026-01-01")]
    return out


def _csv(columns: list[str], rows: list[list[str]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerows([columns, *rows])
    return out.getvalue()


def _bom_rows(rec: Records, build: dict) -> list[list[str]]:
    """The build's indented BOM, quantities multiplied through for one finished unit."""
    rows: list[list[str]] = []

    def walk(parent: str, times: units.Fraction | None, level: int, trail: tuple[str, ...]) -> None:
        for line in rec.lines_of(parent):
            n = line["child"]
            part = rec.by_number.get(n, {})
            got, estimate = units.amount(line["qty"], line["unit"]), line.get("estimate", "")
            each = times * got[0] if times is not None and got else None
            notes = "; ".join(t for t in (f"about {estimate} for each {parent}" if estimate else "", line["notes"]) if t)
            rows.append([str(level), line["item"], n, part.get("rev", ""), part.get("description", ""),
                         part.get("make_buy", ""), show(each) or line["qty"], line["unit"],
                         show(each * int(build["qty_planned"])) if each is not None else line["qty"], notes])
            if n not in trail:
                walk(n, each, level + 1, (*trail, n))

    walk(build["product"], units.Fraction(1), 1, (build["product"],))
    return rows


def _purchasing(s: Shopping) -> tuple[list[str], list[list[str]]]:
    columns = ["kind", "part_number", "description", *(f"per_unit_{d.name}_{d.product}" for d in s.demands), "unit",
               "needed", "with_spares", "on_hand", "to_get", "pack", "pack_price", "packs", "cost", "unit_cost",
               "supplier", "order_number", "link", "notes", "missing"]
    return columns, [
        [_KINDS[i.kind], i.part_number, i.description, *(show(i.per_unit.get(d.name)) for d in s.demands), i.unit,
         *_amounts(i), i.pack, show(i.pack_price), "" if i.packs is None else str(i.packs), show(i.cost, places=2),
         show(i.unit_cost), i.supplier, i.order_number, i.link, "; ".join(i.notes), "; ".join(i.missing)]
        for i in s.items]


def _amounts(i: Item) -> list[str]:
    return [show(i.needed), show(i.with_spares), show(i.on_hand), show(i.to_get)]


def shopping_workbook(rec: Records, g: Group, s: Shopping, today: date) -> bytes:
    buy = [[i.supplier, i.order_number, i.part_number, i.description, show(i.to_get), i.unit, i.pack,
            show(i.pack_price), "" if i.packs is None else str(i.packs), show(i.cost, places=2), i.link,
            "; ".join(i.notes)] for i in s.of("buy") if i.to_get is None or i.to_get]
    make = [[i.part_number, i.description, rec.by_number[i.part_number]["print_iteration"] or
             rec.by_number[i.part_number]["rev"], rec.by_number[i.part_number]["material_spec"], *_amounts(i)]
            for i in s.of("make")]
    ahead = [[i.part_number, i.description, *_amounts(i), show(i.unit_cost), show(i.cost, places=2), i.supplier,
              i.order_number] for i in s.of("component")]
    counted = [[i.part_number, i.description, *_amounts(i), i.unit] for i in s.items if i.on_hand and i.kind != "component"]
    builds = [[b["build_id"], b["product"], _name(rec, b["product"]), b["qty_planned"], b["spares"],
               show(s.unit_costs[b["build_id"]], places=2), b["purpose"]] for b in g.builds]
    amounts = ["needed", "with_spares", "on_hand", "to_get"]
    sheets = [
        ("To buy", ["supplier", "order_number", "part_number", "description", "to_get", "unit", "pack", "pack_price",
                    "packs", "cost", "link", "notes"], buy),
        ("To make", ["part_number", "description", "rev", "material_spec", *amounts], make),
        ("Missing information", ["missing"], [[m] for m in s.missing]),
        ("Builds", ["build", "product", "description", "qty_planned", "spares", "material_in_one", "purpose"], builds),
    ]
    if ahead:
        sheets.insert(1, ("Board components", ["board", "description", *amounts, "unit_cost", "cost", "supplier",
                                               "order_number"], ahead))
    if counted:
        sheets.append(("From stock", ["part_number", "description", *amounts, "unit"], counted))
    total = f"{g.name}: {s.summary}" + (". Printing material isn't included" if make else "")
    return make_workbook(sheets, f"{total}. {_MADE} {today.isoformat()}")


def _name(rec: Records, number: str) -> str:
    return rec.by_number.get(number, {}).get("description", "")


def _build_readme(rec: Records, b: dict) -> str:
    rows = [("Product", f"{b['product']} {_name(rec, b['product'])}"), ("Status", b["status"]),
            ("Quantity planned", b["qty_planned"]), ("Spares", b["spares"]), ("Purpose", b["purpose"]),
            ("Run", f"[{b['run']}](../runs/{b['run']}/{README})" if b["run"] else ""), ("Notes", b["notes"])]
    lines = [f"# {b['build_id']}: {_name(rec, b['product'])}", "", "| | |", "|---|---|",
             *(f"| {k} | {v} |" for k, v in rows if v), ""]
    if b["status"] == "Planned":
        place = f"the run's `{SHOPPING_LIST}`" if b["run"] else f"`{SHOPPING_LIST}`"
        lines += [f"`{BUILD_BOM}` is what it's made of, at the parts' current revs. What to buy and make is in {place}.",
                  "Until the build is opened, both follow the BOMs.", ""]
    return "\n".join([*lines, _MADE, ""])


def _run_readme(rec: Records, run: str) -> str:
    mine = [b for b in rec.builds if b["run"] == run]
    lines = [f"# {run}", "", "Builds bought for and built together.", "",
             "| Build | Product | Quantity | Spares | Status |", "|---|---|---|---|---|",
             *(f"| {b['build_id']} | {b['product']} {_name(rec, b['product'])} | {b['qty_planned']} | {b['spares']} | "
               f"{b['status']} |" for b in mine), *([] if mine else ["", "No builds are in this run now."]), ""]
    if any(b["status"] == "Planned" for b in mine):
        lines += [f"`{SHOPPING_LIST}` is what to buy and make for the planned ones; parts they share are added up once.", ""]
    return "\n".join([*lines, _MADE, ""])


def told(g: Group | None, s: Shopping) -> dict:
    """A shopping list for the agent to answer from: amounts as text, blanks left out."""
    def row(i: Item) -> dict:
        out = {"part_number": i.part_number, "description": i.description, "needed": show(i.needed, i.unit),
               "with_spares": show(i.with_spares, i.unit), "on_hand": show(i.on_hand, i.unit),
               "to_get": show(i.to_get, i.unit), "supplier": i.supplier, "order_number": i.order_number,
               "packs": f"{i.packs} of {i.pack}" if i.packs else "", "cost": money(i.cost) if i.cost else "",
               "unit_cost": f"${show(i.unit_cost)}" if i.unit_cost else "", "notes": "; ".join(i.notes),
               "missing": "; ".join(i.missing)}
        return {k: v for k, v in out.items() if v}

    by_supplier: dict[str, units.Fraction] = {}
    for i in s.items:
        if i.cost:
            by_supplier[i.supplier or "not said"] = by_supplier.get(i.supplier or "not said", units.Fraction(0)) + i.cost
    out = {
        "for": [{"build": d.name, "product": d.product, "quantity": d.qty, "spares": str(d.spares),
                 "material_in_one_unit": money(s.unit_costs[d.name])} for d in s.demands],
        "to_spend": money(s.to_spend), "by_supplier": {k: money(v) for k, v in sorted(by_supplier.items())},
        "costs_are_complete": not s.missing,
        "to_buy": [row(i) for i in s.of("buy")], "bought_ahead_for_boards": [row(i) for i in s.of("component")],
        "to_make": [row(i) for i in s.of("make")], "missing_information": s.missing, "from_stock": s.notes,
        "file": f"{g.folder}/{SHOPPING_LIST}" if g else "",
    }
    return {k: v for k, v in out.items() if v not in ("", [], {})}
