"""What's left to go through when bringing the records up to date with a person.

Done or not is kept in the parts master (`checked`, the day someone last confirmed the
record), so the work can stop and carry on another day, with anyone."""
from __future__ import annotations

from . import rules
from .audit import ERROR, WARNING, Finding, audit
from .store import Records

_KIND = {"100": "finished item", "200": "subassembly", "300": "circuit board", "400": "custom part"}


def _order(rec: Records, top: str) -> list[str]:
    """`top` and every assembly below it, each after the ones it's built from."""
    out: list[str] = []

    def visit(n: str, trail: tuple[str, ...]) -> None:
        if n in out or n in trail or n not in rec.by_number:
            return
        for line in rec.lines_of(n):
            visit(line["child"], (*trail, n))
        if rec.lines_of(n) or rules.class_of(n) in ("100", "200"):
            out.append(n)

    visit(top, ())
    return out


def _live(rec: Records) -> list[dict]:
    return [p for p in rec.parts if p["status"] != "Obsolete"]


def _findings(rec: Records) -> dict[str, list[Finding]]:
    """Errors and warnings by part. BOM findings count against the assembly only."""
    by_part: dict[str, list[Finding]] = {}
    for f in audit(rec):
        if f.severity in (ERROR, WARNING):
            for n in f.parts[:1] if f.check.startswith("B") else f.parts:
                by_part.setdefault(n, []).append(f)
    return by_part


def open_points(rec: Records, part_number: str) -> list[str]:
    return [f.message for f in _findings(rec).get(part_number, [])]


def overview(rec: Records) -> dict:
    """Progress by finished item, and what isn't part of any."""
    found = _findings(rec)
    covered: set[str] = set()
    products = []
    for p in _live(rec):
        n = p["part_number"]
        if rec.used_in(n) or not (rec.lines_of(n) or rules.class_of(n) == "100"):
            continue
        members = {n} | {line["part_number"] for line in rec.tree(n)}
        covered |= members
        products.append({**_progress(rec, members, found), "part_number": n, "description": p["description"],
                         "assemblies": len(_order(rec, n))})
    loose = {p["part_number"] for p in _live(rec)} - covered
    return {
        "products": products,
        "not_on_any_bom": _progress(rec, loose, found) | {"part_numbers": sorted(loose)},
        "whole_register": _progress(rec, {p["part_number"] for p in _live(rec)}, found),
        "folders_not_registered": sorted(set(rec.folders) - set(rec.by_number)),
    }


def _progress(rec: Records, numbers: set[str], found: dict[str, list[Finding]]) -> dict:
    known = [n for n in numbers if n in rec.by_number]
    return {"parts": len(known), "checked": sum(bool(rec.by_number[n]["checked"]) for n in known),
            "with_open_points": sum(n in found for n in known)}


def product(rec: Records, part_number: str) -> dict:
    """One product's assemblies in working order, innermost first, with what is still
    unchecked or open in each."""
    found = _findings(rec)
    out = []
    for n in _order(rec, part_number):
        p = rec.by_number[n]
        lines = []
        for line in rec.lines_of(n):
            child = rec.by_number.get(line["child"], {})
            # An assembly inside this one has its own entry in the list.
            mine = [] if rec.lines_of(line["child"]) else [f.message for f in found.get(line["child"], [])]
            if not child.get("checked") or mine or line["notes"]:
                lines.append({"item": line["item"], "part_number": line["child"],
                              "description": child.get("description", "not in the register"),
                              "qty": f"{line['qty']} {line['unit']}".strip(), "note": line["notes"],
                              "checked": child.get("checked", ""), "open_points": mine})
        out.append({"part_number": n, "kind": _KIND.get(rules.class_of(n), "part"),
                    "description": p["description"], "rev": p["rev"], "checked": p["checked"],
                    "open_points": [f.message for f in found.get(n, [])], "lines_to_check": lines})
    return {"part_number": part_number, "assemblies_in_order": out}
