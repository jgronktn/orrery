"""Do the registers, BOMs and part folders agree? Read-only: reports, never fixes.

The checks and their IDs are the skill's (`references/consistency-checks.md`). Build and
software checks join as those stages arrive."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import drawings, rules
from .store import PartFile, Records

ERROR, WARNING, INFO = "error", "warning", "info"
_ORDER = {ERROR: 0, WARNING: 1, INFO: 2}

_NATIVE_CAD = {"3dm", "sldprt", "sldasm", "f3d", "ipt", "scad", "fcstd"}
_STEP = {"step", "stp"}
_SECRET_FILE = re.compile(r"\.(pem|key|p12|pfx|jks|keystore)$|private[-_ ]?key|credential", re.I)
_BUSINESS_FILE = re.compile(r"(?<![a-z])(nda|invoice|receipt|(?<!api-)contract|cap[-_ ]?table)(?![a-z])", re.I)
_TWO_MATERIALS = re.compile(r"\b(pla|petg|asa|abs|tpu|pc|pa|nylon)\s*(?:/|\bor\b)\s*(pla|petg|asa|abs|tpu|pc|pa|nylon)\b", re.I)


@dataclass
class Finding:
    check: str
    severity: str
    message: str
    parts: list[str] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)
    fix: str = ""


def audit(rec: Records, only: set[str] | None = None) -> list[Finding]:
    """Every finding, worst first. `only`: just those about these part numbers."""
    found = [*_registers(rec), *_sources(rec), *_boms(rec), *_folders(rec), *_drawings(rec),
             *_documents(rec), *_builds(rec)]
    if only is not None:
        found = [f for f in found if only & set(f.parts)]
    return sorted(found, key=lambda f: (_ORDER[f.severity], f.check, f.parts))


def register_errors(rec: Records) -> list[str]:
    """What's outright wrong in the registers and BOMs themselves, whatever the
    folders hold. A change may not add to these."""
    return [f.message for f in (*_registers(rec), *_sources(rec), *_boms(rec), *_builds(rec)) if f.severity == ERROR]


def _registers(rec: Records) -> list[Finding]:
    out: list[Finding] = []
    seen: set[str] = set()
    for p in rec.parts:
        n = p["part_number"]
        if not rules.is_part_number(n):
            out.append(Finding("R1", ERROR, f"'{n}' is not a valid part number", [n]))
            continue
        if n in seen:
            out.append(Finding("R1", ERROR, f"{n} is in the parts master more than once", [n],
                               fix="Give one of them its own number"))
        seen.add(n)
        out += _required(p)
        if m := _TWO_MATERIALS.search(p["material_spec"]):
            out.append(Finding("R4", WARNING, f"{n} names two materials ({m[0]}); a rev has one", [n],
                               fix="Ask which one"))
        out += _revision(rec, p)
        out += _mentions(rec, n, p["notes"], "notes")

    for cls in rules.CLASSES:
        used = {int(n[4:]) for n in rec.taken if rules.is_part_number(n) and n.startswith(cls)}
        gaps = sorted(set(range(1, max(used, default=0))) - used)
        if gaps:
            missing = ", ".join(f"{cls}-{g:05d}" for g in gaps)
            out.append(Finding("R2", ERROR, f"numbers missing from class {cls}: {missing}",
                               fix="Find out what they were; never renumber"))
    for h in rec.history:
        n = h["part_number"]
        if n not in rec.by_number:
            out.append(Finding("R5", WARNING, f"rev history names {n}, which isn't in the register", [n]))
            continue
        out += _mentions(rec, n, f"{h['what_changed']} {h['why']}", "rev history")
        out += _wrong_part(rec, h)
    for register, line in rec.untidy:
        out.append(Finding("R8", INFO, f"stray spaces or a blank row in {register}, line {line}"))
    return out


def _required(p: dict) -> list[Finding]:
    missing = [name for name in ("description", "make_buy", "status") if not p[name]]
    if rules.class_of(p["part_number"]) == "500":
        if not p["material_spec"] and not (p["manufacturer"] and p["manufacturer_pn"]):
            missing.append("manufacturer part or defining spec")
    elif not p["rev"]:
        missing.append("rev")
    if rules.class_of(p["part_number"]) == "400" and not p["material_spec"]:
        missing.append("material_spec")
    if not missing:
        return []
    n = p["part_number"]
    return [Finding("R3", WARNING, f"{n} has no {', '.join(missing)}", [n], fix="Fill in")]


def _revision(rec: Records, p: dict) -> list[Finding]:
    n, rev = p["part_number"], p["rev"]
    if rev and rules.rev_key(rev) is None:
        return [Finding("R6", WARNING, f"{n} has rev '{rev}', which isn't a revision", [n])]
    it = p["print_iteration"]
    if it and rev and it.rsplit(".", 1)[0] != rev:
        return [Finding("R6", WARNING, f"{n} is rev {rev} but its print iteration is {it}", [n])]
    if rules.is_first_rev(rev):
        return []
    rows = rec.history_of(n)
    if not rows:
        return [Finding("R6", WARNING, f"{n} is at rev {rev} with no rev history", [n],
                        fix="Add what changed and why")]
    if rules.design_rev(rows[-1]["to_rev"]) != rev:
        return [Finding("R6", WARNING, f"{n} is at rev {rev} but its history ends at "
                        f"{rows[-1]['to_rev'] or 'nothing'}", [n])]
    return []


def _mentions(rec: Records, n: str, text: str, where: str) -> list[Finding]:
    return [
        Finding("R5", WARNING, f"the {where} of {n} mentions {m}, which isn't in the register", [n])
        for m in rules.numbers_in(text) if m not in rec.by_number
    ]


def _wrong_part(rec: Records, h: dict) -> list[Finding]:
    """A history row that describes some other part by name. One that also gives that
    part's number (as BOM changes do) means to."""
    text, n = h["what_changed"].lower(), h["part_number"]
    own = rec.by_number[n]["description"].lower()
    for p in rec.parts:
        name = p["description"].lower()
        if p["part_number"] != n and " " in name and name in text and own not in text \
                and p["part_number"] not in text:
            return [Finding("R5", WARNING, f"a rev history row for {n} ({rec.by_number[n]['description']}) "
                            f"talks about '{p['description']}', which is {p['part_number']}",
                            [n, p["part_number"]], fix="Check which part it belongs to")]
    return []


def _number(text: str) -> float | None:
    try:
        return float(text.replace("$", "").replace(",", ""))
    except ValueError:
        return None


def _sources(rec: Records) -> list[Finding]:
    out: list[Finding] = []
    for s in rec.sources:
        n = s["part_number"]
        if n not in rec.by_number:
            out.append(Finding("R7", WARNING, f"a source names {n}, which isn't in the register", [n]))
            continue
        price, qty, unit = (_number(s[k]) for k in ("pack_price", "pack_qty", "unit_price"))
        if price is not None and qty and unit is not None and abs(price / qty - unit) > 0.00006:
            out.append(Finding("R7", WARNING, f"{n} from {s['supplier']}: unit price {unit:g} isn't "
                               f"pack price / pack quantity ({price / qty:.4f})", [n], fix="Recalculate"))
    on_boms = {line["child"] for line in rec.bom}
    for n in sorted(on_boms):
        p = rec.by_number.get(n)
        if not p or p["make_buy"] != "Buy":
            continue
        sources = rec.sources_of(n)
        if not sources:
            out.append(Finding("R7", WARNING, f"{n} is on a BOM but has no supplier recorded", [n],
                               fix="Ask where it's bought"))
        elif len(sources) > 1 and not any(
            s["preferred"].lower() in ("yes", "y", "true") for s in sources
        ):
            out.append(Finding("R7", WARNING, f"{n} has {len(sources)} suppliers and none is preferred", [n],
                               fix="Ask which supplier to prefer"))
    by_maker: dict[tuple[str, str], list[str]] = {}
    for p in rec.parts:
        if p["manufacturer_pn"]:
            key = (p["manufacturer"].lower(), p["manufacturer_pn"].lower())
            by_maker.setdefault(key, []).append(p["part_number"])
    for (_, mpn), numbers in by_maker.items():
        if len(numbers) > 1:
            out.append(Finding("R1", ERROR, f"{' and '.join(numbers)} are the same purchased part ({mpn})",
                               numbers, fix="Keep one, make the other Obsolete"))
    return out


def _boms(rec: Records) -> list[Finding]:
    out: list[Finding] = []
    items: dict[str, list[str]] = {}
    pairs: set[tuple[str, str]] = set()
    for line in rec.bom:
        parent, child = line["parent"], line["child"]
        both = [parent, child]
        p, c = rec.by_number.get(parent), rec.by_number.get(child)
        for n, part in ((parent, p), (child, c)):
            if part is None:
                out.append(Finding("B1", ERROR, f"BOM of {parent}: {n} isn't in the register", both))
        if c and c["status"] == "Obsolete":
            out.append(Finding("B1", ERROR, f"BOM of {parent} uses {child}, which is Obsolete", both))
        if p and c and (why := rules.bom_line_problem(p, c)):
            check = "B6" if "fixture" in why else "B2"
            out.append(Finding(check, ERROR, f"BOM of {parent}: {why}", both))
        if (parent, child) in pairs:
            out.append(Finding("B2", ERROR, f"BOM of {parent} lists {child} twice", both))
        pairs.add((parent, child))
        if not line["qty"]:
            out.append(Finding("B4", WARNING, f"BOM of {parent}: {child} has no quantity", both))
        elif line["qty"].upper() != "AR" and _number(line["qty"]) is None:
            out.append(Finding("B4", WARNING, f"BOM of {parent}: '{line['qty']}' isn't a quantity", both))
        if line["item"]:
            items.setdefault(parent, []).append(line["item"])
    if loop := rules.find_cycle(pairs):
        out.append(Finding("B2", ERROR, f"BOM loops back on itself: {' > '.join(loop)}", loop))
    for parent, found in items.items():
        if found and sorted(found, key=lambda i: _number(i) or 0) != [str(i) for i in range(1, len(found) + 1)]:
            out.append(Finding("B3", WARNING, f"BOM of {parent}: item numbers repeat or skip", [parent]))

    parents, children = {a for a, _ in pairs}, {b for _, b in pairs}
    for p in rec.parts:
        n, cls = p["part_number"], rules.class_of(p["part_number"])
        if p["status"] == "Obsolete":
            continue
        if n not in parents and (cls in ("100", "200") or p["make_buy"] == "Modify"):
            out.append(Finding("B5", WARNING, f"{n} ({p['description']}) has no BOM", [n]))
        elif n not in parents | children and cls not in ("100", "900"):
            out.append(Finding("B7", INFO, f"{n} ({p['description']}) isn't used on any BOM", [n]))
        if cls == "300" and "fixture" in p["description"].lower():
            out.append(Finding("B9", INFO, f"{n} is a fixture board numbered as a product board (300 "
                               "instead of 900)", [n], fix="Keep the number; it's a known exception"))
    return out


def _folders(rec: Records) -> list[Finding]:
    out: list[Finding] = []
    for p in rec.parts:
        n, folder = p["part_number"], rec.folders.get(p["part_number"])
        if folder is None:
            out.append(Finding("F1", ERROR, f"{n} ({p['description']}) has no folder", [n]))
            continue
        listed = p["folder"].strip("/")
        if listed and f"engineering/{listed}" != folder:
            out.append(Finding("F1", ERROR, f"{n}: the register says its folder is {listed}", [n], [folder],
                               fix="Correct the register"))
        if re.match(r"\d{3}-\d{5}_X\d+_", folder.rsplit("/", 1)[-1]):
            out.append(Finding("F1", INFO, f"{n}: the folder name carries a rev", [n], [folder]))
        out += _part_files(rec, p)
    for n, folder in rec.folders.items():
        if n not in rec.by_number:
            out.append(Finding("F5", WARNING, f"{n} has a folder but isn't in the register", [n], [folder],
                               fix="Add it to the register"))
    out += _stray_files(rec)
    return out


def _part_files(rec: Records, p: dict) -> list[Finding]:
    n, rev, cls = p["part_number"], p["rev"], rules.class_of(p["part_number"])
    current = [f for f in rec.files(n) if not f.archived]
    if not current:
        return [Finding("F4", INFO, f"{n} ({p['description']}): the folder is empty", [n])]
    out: list[Finding] = []
    misnamed = [f for f in current if f.number != n]
    if misnamed:
        out.append(Finding("F2", INFO if cls == "500" else WARNING,
                           f"{n}: {len(misnamed)} file name(s) don't start with {n}", [n],
                           [f.path for f in misnamed], fix="Rename"))
    if cls == "500":
        return out
    revs = {f.rev for f in current if f.number == n and f.rev}
    ahead = [r for r in revs if rev and _newer(r, rev)]
    if ahead:
        out.append(Finding("F3", WARNING, f"{n}: the folder has rev {', '.join(sorted(ahead))} but the "
                           f"register says {rev}", [n], fix="Bump the rev in the register"))
    behind = _behind(rec, p)
    if behind and not (_is_drawn(rec, p) and _drawing_behind(rec, p)):  # see _drawings
        out.append(Finding("F3", WARNING, f"{n}: {len(behind)} file(s) are older than rev {rev}", [n],
                           [f.path for f in behind], fix="Update them, or move them to archive/"))
    if unmarked := [f for f in current if f.number == n and not f.rev]:
        out.append(Finding("F3", INFO, f"{n}: {len(unmarked)} file name(s) carry no rev", [n],
                           [f.path for f in unmarked]))
    if it := p["print_iteration"]:
        exts = {f.ext for f in current}
        lacking = [name for name, ok in (
            ("CAD", exts & _NATIVE_CAD), ("STEP", exts & _STEP),
            (f"a 3MF at {it}", any(f.ext == "3mf" and f.print_iteration == it for f in current)),
        ) if not ok]
        if lacking:
            out.append(Finding("F4", WARNING, f"{n}: the folder is missing {' and '.join(lacking)}", [n]))
    return out


def _behind(rec: Records, p: dict) -> list[PartFile]:
    """Current files of an older rev than the register's."""
    return [f for f in rec.files(p["part_number"]) if not f.archived and f.number == p["part_number"]
            and f.rev and p["rev"] and _newer(p["rev"], f.rev)]


def _drawing_behind(rec: Records, p: dict) -> PartFile | None:
    drawing = rec.drawing_of(p["part_number"])
    return drawing if drawing and drawing.rev and p["rev"] and _newer(p["rev"], drawing.rev) else None


def _is_drawn(rec: Records, p: dict) -> bool:
    """Does this part have an assembly or modification drawing of its own?"""
    cls = rules.class_of(p["part_number"])
    return cls in ("100", "200") or (rules.has_bom(p) and bool(rec.lines_of(p["part_number"])))


def _drawings(rec: Records) -> list[Finding]:
    out: list[Finding] = []
    for p in rec.parts:
        n = p["part_number"]
        if p["status"] == "Obsolete" or not _is_drawn(rec, p):
            continue
        name = f"{n} ({p['description']})"
        check = drawings.compare(rec, n)
        if check is None:
            if rec.lines_of(n):
                out.append(Finding("D1", WARNING, f"{name} has a BOM but no drawing yet", [n]))
            continue
        at = [check.path]
        if _drawing_behind(rec, p):
            others = len([f for f in _behind(rec, p) if f.path != check.path])
            out.append(Finding("D2", WARNING, f"{name} is at rev {p['rev']} but its drawing is still {check.rev}"
                               + (f", and so are {others} other file(s)" if others else ""),
                               [n], at, fix=f"Upload the {p['rev']} drawing"))
            continue  # an old drawing is expected to differ
        if check.problem:
            out.append(Finding("D3", WARNING, f"{name}: {check.problem}", [n], at))
        if check.differences:
            more = len(check.differences) - 4
            out.append(Finding("D3", ERROR, f"{name}: the drawing and the BOM differ: "
                               + "; ".join(check.differences[:4]) + (f"; and {more} more" if more > 0 else ""),
                               [n], at, fix="Correct whichever is wrong"))
        if check.unnumbered:
            out.append(Finding("D3", WARNING, f"{name}: the drawing lists {', '.join(check.unnumbered)} "
                               "without a part number", [n], at, fix="Give each a part number"))
        if check.renamed:
            out.append(Finding("D3", INFO, f"{name}: {len(check.renamed)} name(s) on the drawing differ from "
                               "the parts master", [n], at))
    return out


def _newer(a: str, b: str) -> bool:
    ka, kb = rules.rev_key(a), rules.rev_key(b)
    return ka is not None and kb is not None and ka > kb


def _stray_files(rec: Records) -> list[Finding]:
    """Things that shouldn't be in the records tree. Names only: a suspected key
    is reported by path and never opened."""
    loose = [
        str(p.relative_to(rec.root)) for p in sorted((rec.root / "engineering/01_parts").glob("*/*"))
        if p.is_file() and p.name != ".gitkeep"
    ]
    out = [Finding("F5", INFO, f"{len(loose)} file(s) sit outside any part folder", paths=loose)] if loose else []
    for sub in ("00_index", "01_parts", "02_builds", "03_docs"):
        base = rec.root / "engineering" / sub
        for p in sorted(base.rglob("*")) if base.is_dir() else []:
            if not p.is_file():
                continue
            rel = str(p.relative_to(rec.root))
            if _SECRET_FILE.search(p.name):
                out.append(Finding("F7", ERROR, "possible key or credential", paths=[rel],
                                   fix="A person should move it out"))
            elif _BUSINESS_FILE.search(p.name):
                out.append(Finding("F7", ERROR, "looks like a business document", paths=[rel],
                                   fix="A person should move it out"))
    return out


def _builds(rec: Records) -> list[Finding]:
    out: list[Finding] = []
    seen: set[str] = set()
    for b in rec.builds:
        name, n = b["build_id"], b["product"]
        product = rec.by_number.get(n)
        if name in seen:
            out.append(Finding("U1", ERROR, f"{name} is in the build register more than once"))
        seen.add(name)
        if product is None:
            out.append(Finding("U1", ERROR, f"{name} builds {n}, which isn't in the register", [n]))
            continue
        if b["status"] != "Planned":
            continue
        if not b["qty_planned"].isdigit():
            out.append(Finding("P3", ERROR, f"{name} has no planned quantity", [n]))
        if product["status"] == "Obsolete":
            out.append(Finding("U1", WARNING, f"{name} is planned, but {n} is Obsolete", [n], fix="Cancel the build"))
        if not (rec.root / "engineering" / b["folder"]).is_dir():
            out.append(Finding("U1", WARNING, f"{name} has no folder", [n], [b["folder"]]))
    for register, key, what in ((rec.on_hand, "part_number", "a stock count"), (rec.components, "board", "a purchase")):
        out += [Finding("U1", WARNING, f"{what} names {r[key]}, which isn't in the register", [r[key]])
                for r in register if r[key] not in rec.by_number]
    return out


def _documents(rec: Records) -> list[Finding]:
    return [
        Finding("C1", WARNING, f"{d['number']} ({d['title']}) isn't at its recorded location",
                paths=[d["location"]])
        for d in rec.documents
        if d["location"].startswith("03_docs/") and not (rec.root / "engineering" / d["location"]).exists()
    ]
