"""The steps a record change is made of. Each checks its own inputs against the skill's
rules and edits the draft in memory; what follows from them (new revs for assemblies,
archiving, overall checks) is worked out once at the end, in `changes.py`."""
from __future__ import annotations

import re
from datetime import date

from . import rules, store, units
from .changes import ChangeRefused, Draft, FileChange, drawing_note
from .store import PARTS_DIR

_MAX_CELL = 1500
_PIECES = re.compile(r"(^|[\d\s])(ea|each|pcs?|pieces?)\.?$", re.I)
DOCUMENT_TYPES = ("PRD", "SRS", "SPEC", "API", "EVTP", "SOW", "REG", "PROC", "LOG", "TMPL")
_DOC_NUMBER = re.compile(r"(?<![A-Z0-9])([A-Z]{3,4})-([A-Z0-9]{2,8})-(\d{3,})(?!\d)")


def _text(value: str | None) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) > _MAX_CELL:
        raise ChangeRefused(f"that text is too long for a register ({len(text)} characters, "
                            f"at most {_MAX_CELL})")
    return text


def _choice(value: str, allowed: tuple[str, ...], what: str) -> str:
    found = next((a for a in allowed if a.lower() == _text(value).lower()), None)
    if found is None:
        raise ChangeRefused(f"{what} must be one of {', '.join(allowed)}, not '{value}'")
    return found


def _day(value: str, what: str) -> str:
    try:
        return date.fromisoformat(_text(value)).isoformat()
    except ValueError as exc:
        raise ChangeRefused(f"{what} must be a date like 2026-12-31, not '{value}'") from exc


def _check_make_buy(cls: str, value: str) -> str:
    value = _choice(value, rules.MAKE_BUY, "make_buy")
    allowed = {"500": ("Buy",), "400": ("Make", "Modify"), "700": rules.MAKE_BUY,
               "900": rules.MAKE_BUY}.get(cls, ("Make",))
    if value not in allowed:
        raise ChangeRefused(f"a class {cls} part is {' or '.join(allowed)}, not {value}. Buy is for catalog items "
                            "used as bought (500); a bought part we alter is a 400 with Modify; anything built to "
                            "our design is Make, whoever builds it")
    return value


def _short_name(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-") or "part"


def _same_item(maker: str, mpn: str, p: dict) -> bool:
    bare = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())  # noqa: E731
    if not bare(mpn) or bare(mpn) != bare(p["manufacturer_pn"]):
        return False
    return not maker or not p["manufacturer"] or bare(maker) == bare(p["manufacturer"])


# ── Parts ───────────────────────────────────────────────────────────


def issue_part_number(
    d: Draft, *, part_class: str, description: str, make_buy: str, short_name: str = "",
    material_spec: str = "", manufacturer: str = "", manufacturer_pn: str = "",
    printed: bool = False, notes: str = "", existing_folder: str = "",
) -> None:
    cls = _text(part_class)
    if cls not in rules.CLASSES:
        raise ChangeRefused(f"there's no class {cls}; the classes are {', '.join(rules.CLASSES)}")
    description = _text(description)
    if not description:
        raise ChangeRefused("a new part needs a description")
    make_buy = _check_make_buy(cls, make_buy)
    maker, mpn = _text(manufacturer), _text(manufacturer_pn)
    if same := next((p for p in d.tables["parts"] if _same_item(maker, mpn, p)), None):
        raise ChangeRefused(f"we already have that part: {d.named(same['part_number'])} "
                            f"({same['manufacturer']} {same['manufacturer_pn']})")

    if existing_folder:
        number = _text(existing_folder)
        if number not in d.base.folders or d.find_part(number):
            raise ChangeRefused(f"{number} isn't a part folder waiting to be registered")
        if rules.class_of(number) != cls:
            raise ChangeRefused(f"{number} isn't class {cls}")
    else:
        number = rules.next_number(cls, d.taken)
        folder = f"{PARTS_DIR}/{rules.CLASSES[cls].folder}/{number}_{_short_name(_text(short_name) or description)}"
        d.files.append(FileChange(action="create_folder", path=folder))
        d.new_folders[number] = folder
    made = cls not in ("500", "800")
    rows = d.tables["parts"]
    at = max((i + 1 for i, p in enumerate(rows) if p["part_number"] < number), default=0)
    d.add("parts", {
        "part_number": number, "description": description, "rev": "X0" if made else "",
        "print_iteration": "X0.1" if made and printed else "", "make_buy": make_buy,
        "status": "Prototype", "material_spec": _text(material_spec), "manufacturer": maker,
        "manufacturer_pn": mpn, "notes": _text(notes),
    }, at)
    d.issued.append(number)
    d.phrases.append(f"New part {number} {description}")


def update_part(
    d: Draft, *, part_number: str, description: str | None = None, make_buy: str | None = None,
    material_spec: str | None = None, manufacturer: str | None = None,
    manufacturer_pn: str | None = None, print_iteration: str | None = None,
    notes: str | None = None, correction: bool = False,
) -> None:
    p = d.part(_text(part_number))
    n, cls = p["part_number"], rules.class_of(p["part_number"])
    given = {"description": description, "make_buy": make_buy, "material_spec": material_spec,
             "manufacturer": manufacturer, "manufacturer_pn": manufacturer_pn,
             "print_iteration": print_iteration, "notes": notes}
    given = {k: _text(v) for k, v in given.items() if v is not None}
    if not given:
        raise ChangeRefused(f"nothing to update on {n}")
    if "make_buy" in given:
        given["make_buy"] = _check_make_buy(cls, given["make_buy"])
    if given.get("description") == "":
        raise ChangeRefused("a part can't be left without a description")

    changed = [k for k, v in given.items() if p[k] != v]
    replaced = [k for k in changed if p[k]]  # filling in a blank is always fine
    if d.was(p) is not None and n not in d.bumped:
        if cls != "500" and "material_spec" in replaced:
            if p["status"] == "Released":
                raise ChangeRefused(f"{n} is Released, so its material can't change without a new rev (bump_rev first)")
            if not correction:
                raise ChangeRefused(f"{n}: the material is part of the design. Bump its rev first (bump_rev), or say "
                                    "it's a correction if the record was simply wrong")
        if cls == "500" and not correction and {"manufacturer", "manufacturer_pn"} & set(replaced):
            raise ChangeRefused(f"{n} is {p['manufacturer']} {p['manufacturer_pn']}. Another maker's item needs its "
                                "own number, unless the record was simply wrong (then say it's a correction)")
    if it := given.get("print_iteration"):
        if p["print_iteration"]:
            raise ChangeRefused(f"{n} already has a print iteration; use bump_rev with kind 'print'")
        if not re.fullmatch(rf"{re.escape(p['rev'])}\.\d+", it) or not p["rev"]:
            raise ChangeRefused(f"{n} is at rev {p['rev'] or '(none)'}, so its print iteration looks like "
                                f"{p['rev'] or 'X0'}.1")
    p |= given
    if changed and d.was(p) is not None:
        d.phrases.append(f"{n}: {', '.join('make/buy' if k == 'make_buy' else k.replace('_', ' ') for k in changed)}")


def bump_rev(
    d: Draft, *, part_number: str, what_changed: str, why: str = "", kind: str = "design", to_rev: str = "",
) -> None:
    p = d.part(_text(part_number))
    n, cls = p["part_number"], rules.class_of(p["part_number"])
    kind, to, what = _choice(kind, ("design", "print"), "kind"), _text(to_rev), _text(what_changed)
    if cls == "500":
        raise ChangeRefused(f"{n} is a bought part, which has no rev")
    if cls == "800":
        raise ChangeRefused("software versions can't be recorded yet; that comes with the release step")
    if p["status"] == "Obsolete":
        raise ChangeRefused(f"{n} is Obsolete")
    if kind == "print":
        it = re.fullmatch(r"(.+)\.(\d+)", p["print_iteration"])
        if not it:
            raise ChangeRefused(f"{n} has no print iteration to bump")
        d.new_rev(p, f"{it[1]}.{int(it[2]) + 1}", what or "Print settings", _text(why), printed_only=True)
        return
    released = p["status"] == "Released"
    if to:
        key, now = rules.rev_key(to), rules.rev_key(p["rev"])
        if key is None or (key[0] == 1) != released:
            raise ChangeRefused(f"'{to}' isn't a rev for a {p['status']} part "
                                f"({'A, B, C' if released else 'X0, X1, X2'})")
        if now is not None and key <= now:
            raise ChangeRefused(f"{n} is already at {p['rev']}, so {to} isn't newer")
    else:
        try:
            to = rules.next_rev(p["rev"])
        except ValueError as exc:
            raise ChangeRefused(str(exc)) from exc
    if not p["rev"] and to == "X0":  # its first rev: nothing has changed yet
        p["rev"] = to
        d.phrases.append(f"{n} rev set to {to}")
        return
    if not what:
        raise ChangeRefused(f"say what changed in {n}, for the rev history")
    d.new_rev(p, to, what, _text(why))


def set_status(d: Draft, *, part_number: str, status: str, why: str = "") -> None:
    p = d.part(_text(part_number))
    n, cls, status = p["part_number"], rules.class_of(p["part_number"]), _choice(status, rules.STATUSES, "status")
    if p["status"] == status:
        raise ChangeRefused(f"{n} is already {status}")
    if p["status"] == "Released" and status == "Prototype":
        raise ChangeRefused(f"{n} is Released. Bump its rev for a change, or make it Obsolete")
    p["status"] = status
    d.phrases.append(f"{n} is now {status}")
    if status == "Released":
        if cls not in ("500", "800"):
            if not p["rev"]:
                raise ChangeRefused(f"{n} has no rev recorded, so it can't be released")
            if p["rev"].startswith("X"):
                d.new_rev(p, "A", "Released", _text(why))
                d.phrases.pop()
                d.phrases[-1] += " at rev A"
        waiting = [line["child"] for line in d.lines(n) if (c := d.find_part(line["child"])) and c["status"] != "Released"]
        if waiting:
            d.notice(f"{n} is released while {len(waiting)} of its parts aren't: {', '.join(waiting[:6])}"
                     + ("…" if len(waiting) > 6 else ""))
    if status == "Obsolete" and why:
        p["notes"] = "; ".join(x for x in (p["notes"], f"Obsolete {d.today.isoformat()}: {_text(why)}") if x)


def set_history(
    d: Draft, *, part_number: str, to_rev: str, what_changed: str = "", why: str = "",
    from_rev: str = "", on: str = "", belongs_to: str = "",
) -> None:
    """Fill in or correct a row of the rev history, without changing any rev."""
    p, to = d.part(_text(part_number)), _text(to_rev)
    n, rows = p["part_number"], d.tables["history"]
    row = next((h for h in rows if h["part_number"] == n and h["to_rev"] == to), None)
    given = {"what_changed": _text(what_changed), "why": _text(why), "from_rev": _text(from_rev),
             "date": _day(on, "on") if on else ""}
    if row is None:
        if belongs_to:
            raise ChangeRefused(f"{n} has no history row for {to or 'a blank rev'}")
        key, now = rules.rev_key(to), rules.rev_key(p["rev"])
        if key is None or now is None or key > now:
            raise ChangeRefused(f"{n} is at rev {p['rev'] or '(none)'}; use bump_rev to move it to {to}")
        if not given["what_changed"]:
            raise ChangeRefused(f"say what changed in {n} at {to}")
        later = next((i for i, h in enumerate(rows) if h["part_number"] == n
                      and (rules.rev_key(h["to_rev"]) or (0,)) > key), None)
        d.add("history", {**given, "part_number": n, "to_rev": to}, later)
        d.phrases.append(f"Rev history of {n} filled in for {to}")
        return
    row |= {k: v for k, v in given.items() if v}
    if belongs_to:
        row["part_number"] = d.part(_text(belongs_to))["part_number"]
    d.phrases.append(f"Rev history of {n} corrected for {to}")


def mark_checked(d: Draft, *, part_numbers: list[str]) -> None:
    """A person confirmed these records are right today. Settles the notes the import
    left on their BOM lines."""
    numbers = [d.part(_text(n))["part_number"] for n in part_numbers]
    if not numbers:
        raise ChangeRefused("say which parts were checked")
    for n in numbers:
        d.part(n)["checked"] = d.today.isoformat()
        for line in d.lines(n):
            if drawing_note(line):
                line["notes"] = ""
    d.phrases.append(f"{numbers[0]} checked" if len(numbers) == 1 else f"{len(numbers)} parts checked")


# ── BOMs ────────────────────────────────────────────────────────────


def _bom_changed(d: Draft, parent: dict, children: tuple[str, ...], why: str, correction: bool) -> None:
    if parent["status"] == "Obsolete":
        raise ChangeRefused(f"{parent['part_number']} is Obsolete")
    if correction and parent["status"] == "Released":
        raise ChangeRefused(f"{parent['part_number']} is Released, so its BOM can't change without a new rev")
    n = parent["part_number"]
    whys = d.bom_why.setdefault(n, [])
    if not correction:
        whys.append(_text(why))
        d.redesigned |= {(n, c) for c in children}


def set_bom_line(
    d: Draft, *, parent: str, child: str, qty: str = "", unit: str = "", item: str = "",
    replaces: str = "", notes: str | None = None, why: str = "", correction: bool = False,
) -> None:
    p, c = d.part(_text(parent)), d.part(_text(child))
    pn, cn, old_n = p["part_number"], c["part_number"], _text(replaces)
    if problem := rules.bom_line_problem(p, c):
        raise ChangeRefused(problem)
    if c["status"] == "Obsolete":
        raise ChangeRefused(f"{cn} is Obsolete")
    pieces = any(_PIECES.search(_text(t)) for t in (qty, unit))  # counted, so no unit
    amount, its_unit = rules.split_qty(_PIECES.sub("", _text(qty)))
    if amount and not rules.is_qty(amount):
        raise ChangeRefused(f"'{qty}' isn't a quantity: give a number, or AR for as required")
    its_unit = "" if pieces else _text(unit) or its_unit
    if (item := _text(item)) and not (item.isdigit() and int(item) > 0):
        raise ChangeRefused(f"'{item}' isn't an item number")

    row, rows = d.line(pn, cn), d.tables["bom"]
    if old_n:
        old = d.line(pn, old_n)
        if old is None:
            raise ChangeRefused(f"{old_n} isn't on the BOM of {pn}")
        if row is not None:
            raise ChangeRefused(f"{cn} is already on the BOM of {pn}. Set its quantity and remove {old_n} instead")
        row = old
        row |= {"child": cn, "notes": "", "estimate": ""}
    elif row is None:
        mine = d.lines(pn)
        used = [int(line["item"]) for line in mine if line["item"].isdigit()]
        at = next((i + 1 for i in range(len(rows) - 1, -1, -1) if rows[i]["parent"] == pn), None)
        made_from = rules.class_of(pn) == "400"
        row = d.add("bom", {"parent": pn, "child": cn,
                            "item": "" if made_from else str(max(used, default=0) + 1)}, at)
    if amount and amount != "AR" and not (its_unit or pieces or row["unit"]):
        if other := next((line["unit"] for line in d.lines_with(cn) if line["unit"]), ""):
            raise ChangeRefused(f"{cn} is measured in {other} on other BOMs, so say the unit ('ea' if you mean pieces)")
    if amount:
        row["qty"] = amount
        if amount != "AR":
            row["estimate"] = ""
    if its_unit or pieces or amount == "AR":  # otherwise the unit stays as it was
        row["unit"] = "" if amount == "AR" else its_unit
    if not row["qty"]:
        raise ChangeRefused(f"how many {cn} does one {pn} need? Give a number, or AR for as required")
    if item:
        row["item"] = item
    if notes is not None:
        row["notes"] = _text(notes)
    elif drawing_note(row):
        row["notes"] = ""  # the line has been dealt with
    _bom_changed(d, p, (cn, old_n), why, correction)


def remove_bom_line(d: Draft, *, parent: str, child: str, why: str = "", correction: bool = False) -> None:
    p = d.part(_text(parent))
    row = d.line(p["part_number"], _text(child))
    if row is None:
        raise ChangeRefused(f"{child} isn't on the BOM of {p['part_number']}")
    rows = d.tables["bom"]
    rows.pop(next(i for i, line in enumerate(rows) if line is row))
    _bom_changed(d, p, (row["child"],), why, correction)


# ── Suppliers ───────────────────────────────────────────────────────


def _price(value: str, what: str) -> str:
    text = _text(value).replace("$", "").replace(",", "")
    try:
        if float(text) <= 0:
            raise ValueError
    except ValueError as exc:
        raise ChangeRefused(f"{what} must be a number above zero, not '{value}'") from exc
    return text


def set_source(
    d: Draft, *, part_number: str, supplier: str, supplier_order_number: str | None = None,
    link: str | None = None, pack_price: str | None = None, pack_qty: str | None = None,
    minimum_order: str | None = None, lead_time: str | None = None, preferred: bool | None = None,
    corrected_name: str = "",
) -> None:
    n, supplier = d.part(_text(part_number))["part_number"], _text(supplier)
    if not supplier:
        raise ChangeRefused("say which supplier")
    mine = [s for s in d.tables["sources"] if s["part_number"] == n]
    row = next((s for s in mine if s["supplier"].lower() == supplier.lower()), None)
    if row is None:
        rows = d.tables["sources"]
        at = max((i + 1 for i, s in enumerate(rows) if s["part_number"] <= n), default=0)
        row = d.add("sources", {"part_number": n, "supplier": supplier}, at)
    if name := _text(corrected_name):
        if any(s is not row and s["supplier"].lower() == name.lower() for s in mine):
            raise ChangeRefused(f"{n} already has {name} as a supplier")
        row["supplier"] = name
    if link and not re.match(r"https?://\S+$", _text(link)):
        raise ChangeRefused(f"'{link}' isn't a web address")
    given = {"supplier_order_number": supplier_order_number, "link": link, "minimum_order": minimum_order,
             "lead_time": lead_time}
    row |= {k: _text(v) for k, v in given.items() if v is not None}
    if pack_price is not None or pack_qty is not None:
        if pack_price is not None:
            row["pack_price"] = _price(pack_price, "pack_price")
        if pack_qty is not None:
            if not (pack := units.parse(_text(pack_qty))) or not pack[0]:
                raise ChangeRefused(f"'{pack_qty}' isn't a pack size: give a number of pieces, or an amount like 100 ft")
            row["pack_qty"], row["pack_unit"] = units.show(pack[0]), pack[1]
        row["pack_qty"] = row["pack_qty"] or "1"
        if row["pack_price"]:
            each = float(_price(row["pack_price"], "pack_price")) / float(_price(row["pack_qty"], "pack_qty"))
            row["unit_price"] = f"{each:.4f}".rstrip("0").rstrip(".")
        row["last_checked"] = d.today.isoformat()
    if preferred is not None:
        for s in mine:
            if preferred and s is not row and s["preferred"]:
                s["preferred"] = ""
        row["preferred"] = "Yes" if preferred else ""
    d.phrases.append(f"Supplier {row['supplier']} for {n}")


# ── Documents ───────────────────────────────────────────────────────


def _document_numbers_in_use(d: Draft) -> set[str]:
    base = d.base.root / store.ENGINEERING
    names = (p.name for p in base.rglob("*") if p.is_file())
    return {m[0] for name in names for m in _DOC_NUMBER.finditer(name)} | {
        r["number"] for r in d.tables["documents"]}


def _location(value: str) -> str:
    loc = _text(value).strip("/").removeprefix(f"{store.ENGINEERING}/")
    if ".." in loc.split("/"):
        raise ChangeRefused(f"'{value}' isn't a place in the engineering folder")
    return loc


def _check_location(d: Draft, number: str, loc: str) -> None:
    if not loc:
        d.notice(f"{number}: no location recorded yet.")
    elif not re.match(r"https?://", loc) and not (d.base.root / store.ENGINEERING / loc).exists():
        d.notice(f"{number}: nothing is at engineering/{loc} yet.")


def issue_document_number(
    d: Draft, *, doc_type: str, scope: str, title: str, location: str = "", rev: str = "0.1",
    status: str = "Draft", notes: str = "",
) -> None:
    kind, scope, title = _choice(doc_type, DOCUMENT_TYPES, "the document type"), _text(scope).upper(), _text(title)
    if not re.fullmatch(r"[A-Z0-9]{2,8}", scope):
        raise ChangeRefused(f"'{scope}' isn't a scope: use SYS, or a short product code")
    if not title:
        raise ChangeRefused("a document needs a title")
    loc = _location(location)
    if loc and (same := next((r for r in d.tables["documents"] if r["location"] == loc), None)):
        raise ChangeRefused(f"engineering/{loc} is already registered as {same['number']}")
    used = [int(m[3]) for n in _document_numbers_in_use(d) if (m := _DOC_NUMBER.fullmatch(n))
            and (m[1], m[2]) == (kind, scope)]
    number = f"{kind}-{scope}-{max(used, default=0) + 1:03d}"
    d.add("documents", {"number": number, "title": title, "rev": _text(rev) or "0.1",
                        "status": _text(status) or "Draft", "location": loc, "notes": _text(notes)})
    d.issued.append(number)
    d.phrases.append(f"New document {number} {title}")
    _check_location(d, number, loc)


def update_document(
    d: Draft, *, number: str, rev: str = "", status: str = "", title: str = "", location: str = "",
    notes: str | None = None, what_changed: str = "", why: str = "",
) -> None:
    n = _text(number).upper()
    row = next((r for r in d.tables["documents"] if r["number"] == n), None)
    if row is None:
        raise ChangeRefused(f"{n} isn't in the document register")
    before, to = row["rev"], _text(rev)
    given = {"rev": to, "status": _text(status), "title": _text(title), "location": _location(location)}
    row |= {k: v for k, v in given.items() if v}
    if notes is not None:
        row["notes"] = _text(notes)
    if to and to != before:
        old, new = _version(before), _version(to)
        if old and new and new <= old:
            raise ChangeRefused(f"{n} is already at {before}, so {to} isn't newer")
        if not _text(what_changed):
            raise ChangeRefused(f"say what changed in {n}, for the document history")
        d.add("document_history", {"date": d.today.isoformat(), "number": n, "from_rev": before, "to_rev": to,
                                   "what_changed": _text(what_changed), "why": _text(why)})
        d.phrases.append(f"{n} {before or 'no rev'} → {to}")
    else:
        d.phrases.append(f"{n} updated")
    if given["location"]:
        _check_location(d, n, row["location"])


def _version(rev: str) -> tuple[int, ...] | None:
    return tuple(int(x) for x in rev.split(".")) if re.fullmatch(r"\d+(\.\d+)*", rev) else None


# ── Part folders ────────────────────────────────────────────────────


def tidy_folder(
    d: Draft, *, part_number: str, renames: list[dict] | None = None, archive: list[str] | None = None,
) -> None:
    """Rename files to the rules and move superseded ones into archive/. Creates the
    folder if the part has none."""
    p = d.part(_text(part_number))
    n, cls = p["part_number"], rules.class_of(p["part_number"])
    if n not in d.base.folders:
        if n in d.new_folders:
            raise ChangeRefused(f"{n} gets its folder in this change; there's nothing to tidy yet")
        d.new_folders[n] = f"{PARTS_DIR}/{rules.CLASSES[cls].folder}/{n}_{_short_name(p['description'])}"
        d.files.append(FileChange(action="create_folder", path=d.new_folders[n]))
        d.phrases.append(f"Folder for {n}")
        return
    current = [f for f in d.base.files(n) if not f.archived]

    def pick(name: str) -> store.PartFile:
        wanted = _text(name)
        f = next((f for f in current if wanted in (f.path, f.name)), None)
        if f is None:
            raise ChangeRefused(f"there's no current file '{wanted}' in the folder of {n}")
        if f.path in d.archived or any(c.path == f.path for c in d.files):
            raise ChangeRefused(f"'{f.name}' is already moved in this change")
        return f

    for name in archive or []:
        d.archive(pick(name).path)
    for r in renames or []:
        f, new = pick(r.get("file", "")), _text(r.get("new_name"))
        named = store.parse_file(new)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", new) or named.number != n:
            raise ChangeRefused(f"'{new}' must start with {n} and use only letters, digits, '.', '_' and '-'")
        if named.ext != f.ext:
            raise ChangeRefused(f"a rename can't change the file type ({f.name} → {new})")
        if cls not in ("500", "800") and not named.rev:
            raise ChangeRefused(f"'{new}' needs the rev after the number, like {n}_{p['rev'] or 'X0'}_name.{f.ext}")
        to = f"{f.path.rsplit('/', 1)[0]}/{new}"
        leaving = {c.path for c in d.files}
        if (to not in leaving and (d.base.root / to).exists()) or any(c.to == to for c in d.files):
            raise ChangeRefused(f"there's already a file called {new}")
        d.files.append(FileChange(action="rename", path=f.path, to=to))
    d.phrases.append(f"Folder of {n} tidied")


OPS = {f.__name__: f for f in (
    issue_part_number, update_part, bump_rev, set_status, set_history, mark_checked, set_bom_line,
    remove_bom_line, set_source, issue_document_number, update_document, tidy_folder,
)}
