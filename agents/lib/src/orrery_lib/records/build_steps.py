"""The steps for planning builds and buying for them: builds, stock counts, parts bought
ahead for a board, and estimates. Like `steps.py`, they only edit the draft."""
from __future__ import annotations

import re
from fractions import Fraction

from . import boards, rules, store, units
from .changes import ChangeRefused, Draft, FileChange
from .purchasing import Spares
from .steps import _day, _price, _short_name, _text

_MONTH = re.compile(r"20\d\d-(0[1-9]|1[0-2])")


def _whole(value: str, what: str, least: int = 1) -> int:
    text = _text(value).replace(",", "")
    if not text.isdigit() or int(text) < least:
        raise ChangeRefused(f"{what} must be a whole number of at least {least}, not '{value}'")
    return int(text)


def _spares(d: Draft, spares: str, part_spares: list[dict] | None) -> str:
    text = "; ".join([_text(spares), *(f"{_text(s.get('part_number'))}: {_text(s.get('spares'))}" for s in part_spares or [])])
    if not _text(spares):
        raise ChangeRefused("ask how many spares to include: a percentage (10%), a number of extra units (2 units), or none")
    try:
        found = Spares.read(text)
    except ValueError as exc:
        raise ChangeRefused(str(exc)) from exc
    for number, _ in found.by_part:
        d.part(number)
    return str(found)


def _run_name(d: Draft, run: str, month: str) -> str:
    """An existing run by its name or the end of it, or a new one: <month>_<name>."""
    wanted = _short_name(re.sub(r"^20\d\d-\d\d[_ -]", "", _text(run)))
    known = dict.fromkeys(b["run"] for b in d.tables["builds"] if b["run"])
    same = [r for r in known if r.partition("_")[2] == wanted]
    return next((r for r in same if r.startswith(month)), None) or (same[-1] if same else f"{month}_{wanted}")


def _planned(d: Draft, build_id: str) -> dict:
    row = next((b for b in d.tables["builds"] if b["build_id"] == _text(build_id).upper()), None)
    if row is None:
        raise ChangeRefused(f"there's no build {build_id}")
    if row["status"] != "Planned":
        raise ChangeRefused(f"{row['build_id']} is {row['status']}, so it can't be changed")
    return row


def plan_build(
    d: Draft, *, product: str, qty: str, spares: str = "", part_spares: list[dict] | None = None, run: str = "",
    month: str = "", purpose: str = "", notes: str = "",
) -> None:
    p = d.part(_text(product))
    n = p["part_number"]
    if p["status"] == "Obsolete":
        raise ChangeRefused(f"{n} is Obsolete")
    if rules.class_of(n) not in ("100", "200", "300") or not d.lines(n):
        raise ChangeRefused(f"{n} {p['description']} has no BOM recorded, so there's nothing to build it from")
    count, extra = _whole(qty, "how many to build"), _spares(d, spares, part_spares)
    month = _text(month) or d.today.isoformat()[:7]
    if not _MONTH.fullmatch(month):
        raise ChangeRefused(f"the month looks like 2027-01, not '{month}'")
    used = [int(b[2:]) for b in d.base.builds_taken | {b["build_id"] for b in d.tables["builds"]} if b[2:].isdigit()]
    build_id = f"B-{max(used, default=0) + 1:04d}"
    folder = f"{store.BUILDS_DIR}/{build_id}_{n}_{month}"
    run_name = _run_name(d, run, month) if _text(run) else ""
    d.files.append(FileChange(action="create_folder", path=folder))
    if run_name and run_name not in {b["run"] for b in d.tables["builds"]}:
        d.files.append(FileChange(action="create_folder", path=f"{store.RUNS_DIR}/{run_name}"))
    d.add("builds", {
        "build_id": build_id, "product": n, "qty_planned": str(count), "spares": extra, "status": "Planned",
        "run": run_name, "purpose": _text(purpose), "notes": _text(notes),
        "folder": folder.removeprefix(f"{store.ENGINEERING}/"),
    })
    d.issued.append(build_id)
    d.phrases.append(f"New build {build_id}: {count} × {d.named(n)}")


def change_build(
    d: Draft, *, build_id: str, qty: str = "", spares: str = "", part_spares: list[dict] | None = None,
    run: str = "", leave_run: bool = False, purpose: str | None = None, notes: str | None = None,
    cancel: bool = False, why: str = "",
) -> None:
    b = _planned(d, build_id)
    n = b["build_id"]
    if cancel:
        b["status"] = "Cancelled"
        reason = f"Cancelled {d.today.isoformat()}" + (f": {_text(why)}" if _text(why) else "")
        b["notes"] = "; ".join(x for x in (b["notes"], reason) if x)
        d.phrases.append(f"{n} is now Cancelled")
        return
    said = []
    if _text(qty):
        was, b["qty_planned"] = b["qty_planned"], str(_whole(qty, "how many to build"))
        said.append(f"quantity {was} → {b['qty_planned']}")
    if _text(spares) or part_spares:
        # Spares for one part leave the rest as they were.
        kept = Spares.read(b["spares"])
        mine = {s["part_number"] for s in part_spares or []}
        parts = [{"part_number": k, "spares": v} for k, v in kept.by_part if k not in mine and not _text(spares)]
        b["spares"] = _spares(d, _text(spares) or kept.default, [*parts, *(part_spares or [])])
        said.append(f"spares {b['spares']}")
    if leave_run:
        b["run"] = ""
        said.append("on its own")
    elif _text(run):
        b["run"] = _run_name(d, run, b["folder"].rsplit("_", 1)[-1])
        said.append(f"in run {b['run']}")
        folder = f"{store.RUNS_DIR}/{b['run']}"
        if not (d.base.root / folder).is_dir() and all(f.path != folder for f in d.files):
            d.files.append(FileChange(action="create_folder", path=folder))
    for name, value in (("purpose", purpose), ("notes", notes)):
        if value is not None:
            b[name] = _text(value)
            said.append(name)
    if not said:
        raise ChangeRefused(f"say what to change about {n}")
    d.phrases.append(f"{n}: {', '.join(said)}")


def set_on_hand(d: Draft, *, counts: list[dict]) -> None:
    """Each count: part_number, qty ("40", "30 ft"), received (add to the count), notes."""
    if not counts:
        raise ChangeRefused("say which parts were counted")
    for c in counts:
        n = d.part(_text(c.get("part_number")))["part_number"]
        got = units.parse(_text(c.get("qty")))
        if got is None:
            raise ChangeRefused(f"{n}: '{c.get('qty')}' isn't a count: give a number, with its unit if it's measured (30 ft)")
        value, unit = got
        used_in = next((u for line in d.lines_with(n) if (u := units.unit_name(line["unit"]))), "")
        if used_in and units.convert(value, unit, used_in) is None:
            raise ChangeRefused(f"{n} is used by the {used_in}, so count it as a length, volume or weight, not {c.get('qty')}")
        if unit and not used_in and any(line["qty"].upper() != "AR" for line in d.lines_with(n)):
            raise ChangeRefused(f"{n} is used in pieces, so count pieces, not {unit}")
        if not unit and value.denominator != 1:
            raise ChangeRefused(f"{n}: {c.get('qty')} pieces isn't a whole number")
        row = next((s for s in d.tables["on_hand"] if s["part_number"] == n), None)
        if row is None:
            rows = d.tables["on_hand"]
            row = d.add("on_hand", {"part_number": n}, sum(s["part_number"] < n for s in rows))
        elif c.get("received") and (before := units.amount(row["qty"], row["unit"])):
            if (more := units.convert(value, unit, before[1])) is None:
                raise ChangeRefused(f"{n} was counted in {before[1] or 'pieces'}, so say what arrived the same way")
            value, unit = before[0] + more, before[1]
        row |= {"qty": units.show(value), "unit": unit, "counted": d.today.isoformat()}
        if c.get("notes") is not None:
            row["notes"] = _text(c["notes"])
    first = counts[0]["part_number"]
    d.phrases.append(f"Stock of {first} is {units.show(value, unit)}" if len(counts) == 1 else f"Stock of {len(counts)} parts")


def buy_board_component(
    d: Draft, *, board: str, component: str, qty: str, paid: str = "", supplier: str = "",
    supplier_order_number: str = "", per_board: str = "", bought: str = "", notes: str = "",
) -> None:
    """Components bought ahead for a circuit board, outside its assembled price."""
    b, name = d.part(_text(board))["part_number"], _text(component)
    if rules.class_of(b) != "300":
        raise ChangeRefused(f"{b} isn't a circuit board (class 300)")
    if inner := [line["child"] for line in d.lines(b) if rules.class_of(line["child"]) == "300"]:
        raise ChangeRefused(f"{b} is built up from {d.named(inner[0])}. Record it against that board, which is the one "
                            "that comes with components on it")
    if not name:
        raise ChangeRefused("say which component, by its manufacturer part number if you have it")
    count = _whole(qty, "how many were bought")
    bare = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())  # noqa: E731
    listed = [c for c in boards.components(d.base) if c.board == b]
    found = next((c for c in listed if bare(name) in (bare(c.mpn), bare(c.supplier_number)) and bare(name)), None)
    if found:
        name = found.mpn or found.supplier_number
    each = _text(per_board) or (found.qty if found else "")
    if not each:
        raise ChangeRefused(f"{name} isn't on the component list of {b}, so say how many go on each board")
    if not found and listed:
        d.notice(f"{name} isn't on the component list in the folder of {b}. Check the part number.")
    total = _price(paid, "what was paid") if _text(paid) else ""
    row = {
        "board": b, "component": name, "description": found.value if found else "", "supplier": _text(supplier),
        "supplier_order_number": _text(supplier_order_number), "per_board": str(_whole(each, "how many go on a board")),
        "qty_bought": str(count), "paid": total, "unit_cost": units.show(Fraction(total) / count) if total else "",
        "qty_left": str(count), "bought": _day(bought, "bought") if bought else d.today.isoformat(), "notes": _text(notes),
    }
    same = ("board", "component", "supplier_order_number", "qty_bought", "paid", "bought")
    if any(all(r[k] == row[k] for k in same) for r in d.tables["components"]):
        raise ChangeRefused(f"that purchase of {name} for {b} is already recorded")
    d.add("components", row)
    if not total:
        d.notice(f"{name}: no price recorded, so the cost of {b} leaves it out.")
    d.phrases.append(f"Bought {count} × {name} for {b}")


def count_board_component(d: Draft, *, board: str, component: str, left: str) -> None:
    """How many of a bought-ahead component are left, after boards were made."""
    b, bare = _text(board), _text(component).lower()
    rows = [r for r in d.tables["components"] if r["board"] == b and r["component"].lower() == bare]
    if not rows:
        raise ChangeRefused(f"no purchase of {component} is recorded for {b}")
    remaining = total = _whole(left, "how many are left", 0)
    if total > sum(int(r["qty_bought"]) for r in rows):
        raise ChangeRefused(f"that's more {component} than the purchases recorded for {b}. Record the missing purchase first")
    for r in reversed(rows):  # the oldest are used first
        r["qty_left"] = str(min(remaining, int(r["qty_bought"])))
        remaining -= int(r["qty_left"])
    d.phrases.append(f"{total} × {rows[0]['component']} left for {b}")


def set_estimate(d: Draft, *, parent: str, child: str, estimate: str) -> None:
    """Roughly how much an "as required" line takes, so it can be bought. Not a change
    to the design, so no rev."""
    row = d.line(_text(parent), _text(child))
    if row is None:
        raise ChangeRefused(f"{child} isn't on the BOM of {parent}")
    if row["qty"].upper() != "AR":
        raise ChangeRefused(f"{child} has a quantity on the BOM of {parent} ({row['qty']} {row['unit']}".rstrip()
                            + "), so it needs no estimate")
    got = units.parse(_text(estimate))
    if got is None:
        raise ChangeRefused(f"'{estimate}' isn't an amount, like 2 mL or 0.5 g")
    row["estimate"] = units.show(*got)
    d.phrases.append(f"{row['child']} is about {row['estimate']} for each {row['parent']}")


OPS = {f.__name__: f for f in (
    plan_build, change_build, set_on_hand, buy_board_component, count_board_component, set_estimate,
)}
