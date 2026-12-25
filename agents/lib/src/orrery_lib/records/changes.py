"""Work out a change to the engineering records: requested steps in, the exact rows and
files it would touch out. Writes nothing.

The agent plans a change to show it; the backend plans the same steps again when an
admin approves, checks that the result is still what they were shown, and writes it
(`orrery_backend.engineering.records`). The steps themselves are in `steps.py`."""
from __future__ import annotations

import inspect
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from . import purchasing, rules, store
from .audit import register_errors
from .store import DRAWING_SAYS, REGISTERS, Records

KIND = "record_change"  # the proposal kind

REGISTER_NAMES = {
    "parts": "Parts master", "sources": "Suppliers", "history": "Rev history",
    "bom": "BOM", "documents": "Document register", "document_history": "Document history",
    "builds": "Builds", "on_hand": "Stock counts", "components": "Bought for boards",
}
_APART = {REGISTER_NAMES[r] for r in ("builds", "on_hand", "components")}
_log = logging.getLogger("orrery.records")


# Which fields of an added row are worth repeating in text; its title has the rest.
_TOLD = {"rev", "qty", "unit", "item", "to_rev", "what_changed", "why", "material_spec", "manufacturer",
         "manufacturer_pn", "pack_price", "pack_qty", "location", "qty_planned", "spares", "run", "per_board",
         "qty_bought", "paid", "estimate"}


class ChangeRefused(ValueError):
    """The change breaks a rule, or no longer fits the records. The message says why."""


class FieldChange(BaseModel):
    name: str
    before: str = ""
    after: str = ""


class RowChange(BaseModel):
    register_name: str
    title: str  # what the row is about, e.g. "100-00001 · 500-00005 Washer"
    change: Literal["added", "changed", "removed"]
    fields: list[FieldChange]


class FileChange(BaseModel):
    action: Literal["create_folder", "archive", "rename"]
    path: str
    to: str = ""


class ChangePreview(BaseModel):
    """What the person approving sees, and what they then get."""

    summary: str
    rows: list[RowChange] = Field(default_factory=list)
    files: list[FileChange] = Field(default_factory=list)
    issued: list[str] = Field(default_factory=list)  # numbers, provisional until approved
    notices: list[str] = Field(default_factory=list)  # things to know, or to do by hand

    def lines(self) -> list[str]:
        """The rows and files as text, one per line."""
        out = []
        for r in self.rows:
            shown = r.fields if r.change == "changed" else [f for f in r.fields if r.change == "added" and f.name in _TOLD]
            detail = "; ".join(f"{f.name} {f.before or '(blank)'} → {f.after or '(blank)'}" if r.change == "changed"
                               else f"{f.name} {f.after}" for f in shown)
            out.append(f"{r.register_name}: {r.change} {r.title}" + (f" ({detail})" if detail else ""))
        return out + [f"{f.action.replace('_', ' ')} {f.path}" + (f" → {f.to}" if f.to else "") for f in self.files]

    def about(self) -> set[str]:
        """The parts and documents whose rows it changes, leaving out new numbers. A
        build, a stock count or a purchase for a board isn't a change to the part."""
        found = {(r.title.split(" ", 1)[0], r.register_name) for r in self.rows}
        return {f"{n} ({where.lower()})" if where in _APART else n for n, where in found if n not in self.issued}


class RecordChange(BaseModel):
    """The payload of a `record_change` proposal."""

    steps: list[dict]
    prepared_on: date
    preview: ChangePreview
    replaces: str | None = None  # an earlier proposal, still waiting, that this one replaces


@dataclass
class Plan:
    preview: ChangePreview
    after: Records  # the registers as they would be
    changed: list[str]  # which registers have changes
    issued_by: list[str | None] = field(default_factory=list)  # the number each step was given
    real: dict[str, str] = field(default_factory=dict)  # number a step was shown → the one issued now


@dataclass
class Draft:
    """The records with the steps so far applied, in memory."""

    base: Records
    today: date
    tables: dict[str, list[dict]] = field(init=False)
    files: list[FileChange] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    phrases: list[str] = field(default_factory=list)  # the summary, piece by piece
    issued: list[str] = field(default_factory=list)
    real: dict[str, str] = field(default_factory=dict)  # provisional number → the one issued now
    new_folders: dict[str, str] = field(default_factory=dict)
    bumped: set[str] = field(default_factory=set)  # parts given a new design rev here
    reprinted: set[str] = field(default_factory=set)  # parts given a new print iteration
    archived: set[str] = field(default_factory=set)  # files already on their way to archive/
    # BOM edits by parent: why the design changed (empty if only the record was wrong),
    # and which (parent, child) lines are design changes, not corrections.
    bom_why: dict[str, list[str]] = field(default_factory=dict)
    redesigned: set[tuple[str, str]] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.tables, self._was = {}, {}
        for key in REGISTERS:
            self.tables[key] = [dict(row) for row in getattr(self.base, key)]
            # Holds each copy too, so its id can't be taken by a later row.
            self._was |= {id(new): (new, old) for new, old in zip(self.tables[key], getattr(self.base, key))}

    # ── looking things up ──

    def find_part(self, number: str) -> dict | None:
        return next((p for p in self.tables["parts"] if p["part_number"] == number), None)

    def part(self, number: str) -> dict:
        if (p := self.find_part(number)) is None:
            raise ChangeRefused(f"{number or 'a blank number'} isn't in the parts master")
        return p

    def named(self, number: str) -> str:
        p = self.find_part(number)
        return f"{number} {p['description']}" if p else number

    def lines(self, parent: str) -> list[dict]:
        return [line for line in self.tables["bom"] if line["parent"] == parent]

    def lines_with(self, child: str) -> list[dict]:
        return [line for line in self.tables["bom"] if line["child"] == child]

    def line(self, parent: str, child: str) -> dict | None:
        return next((line for line in self.lines(parent) if line["child"] == child), None)

    def was(self, row: dict) -> dict | None:
        """The row before this change, or None if the change adds it."""
        return self._was.get(id(row), (None, None))[1]

    @property
    def taken(self) -> set[str]:
        return self.base.taken | {p["part_number"] for p in self.tables["parts"]}

    # ── changing things ──

    def add(self, register: str, row: dict, at: int | None = None) -> dict:
        full = {c: "" for c in REGISTERS[register][1]} | row
        rows = self.tables[register]
        rows.insert(len(rows) if at is None else at, full)
        return full

    def notice(self, text: str) -> None:
        if text not in self.notices:
            self.notices.append(text)

    def new_rev(self, part: dict, to: str, what: str, why: str, *, printed_only: bool = False) -> None:
        """Move a part to a rev, or just its print iteration, and record it."""
        number = part["part_number"]
        before = part["print_iteration"] if printed_only else part["rev"]
        if printed_only:
            part["print_iteration"] = to
            self.reprinted.add(number)
        else:
            if number in self.bumped:
                raise ChangeRefused(f"{number} already gets a new rev in this change")
            part["rev"] = to
            if part["print_iteration"]:
                part["print_iteration"] = f"{to}.1"
            self.bumped.add(number)
        self.add("history", {"date": self.today.isoformat(), "part_number": number, "from_rev": before,
                             "to_rev": to, "what_changed": what, "why": why})
        self.phrases.append(f"{number} {before or 'no rev'} → {to}")

    def archive(self, path: str) -> None:
        folder, name = self.base.folders[_owner(self.base, path)], path.rsplit("/", 1)[-1]
        going = {f.to for f in self.files}
        stem, dot, ext = name.rpartition(".")
        target, i = f"{folder}/archive/{name}", 1
        while target in going or (self.base.root / target).exists():
            target, i = f"{folder}/archive/{stem or ext}-{i}{dot if stem else ''}{ext if stem else ''}", i + 1
        self.files.append(FileChange(action="archive", path=path, to=target))
        self.archived.add(path)


def _owner(rec: Records, path: str) -> str:
    return next(n for n, folder in rec.folders.items() if path.startswith(f"{folder}/"))


def _use_real_numbers(value: Any, real: dict[str, str]) -> Any:
    """Swap provisional numbers for the ones issued now, wherever they appear."""
    if not real:
        return value
    if isinstance(value, str):
        return re.sub("|".join(map(re.escape, real)), lambda m: real[m[0]], value)
    if isinstance(value, list):
        return [_use_real_numbers(v, real) for v in value]
    if isinstance(value, dict):
        return {k: _use_real_numbers(v, real) for k, v in value.items()}
    return value


def plan(rec: Records, steps: list[dict], today: date) -> Plan:
    """Apply the steps in order to a copy of `rec`. Raises ChangeRefused."""
    from . import build_steps
    from .steps import OPS

    d, ops = Draft(rec, today), OPS | build_steps.OPS
    issued_by: list[str | None] = []
    for step in steps:
        args = _use_real_numbers({k: v for k, v in step.items() if k not in ("op", "issued")}, d.real)
        op = ops.get(step.get("op", ""))
        if op is None:
            raise ChangeRefused(f"there's no '{step.get('op')}' step")
        try:
            inspect.signature(op).bind(d, **args)
        except TypeError as exc:
            raise ChangeRefused(f"bad '{step['op']}' step: {exc}") from exc
        before = len(d.issued)
        op(d, **args)
        issued_by.append(d.issued[-1] if len(d.issued) > before else None)
        if issued_by[-1]:
            d.real[step.get("issued") or d.issued[-1]] = d.issued[-1]
    p = _finish(d)
    p.issued_by, p.real = issued_by, d.real
    return p


def with_numbers(steps: list[dict], p: Plan) -> list[dict]:
    """The steps of a plan, naming the numbers it issued: each step that gets one says
    which, and steps that refer to it by an older provisional number are brought along."""
    return [{**_use_real_numbers(step, p.real), **({"issued": n} if n else {})}
            for step, n in zip(steps, p.issued_by, strict=True)]


# ── After the steps ─────────────────────────────────────────────────


def _bom_differences(d: Draft, parent: str) -> tuple[list[str], list[str]]:
    """What happened to a parent's BOM, in words: what changed in the design, and what
    was only put right in the record."""
    before = {line["child"]: line for line in d.base.lines_of(parent)}
    after = {line["child"]: line for line in d.lines(parent)}
    amount = lambda line: " ".join(x for x in (line["qty"], line["unit"]) if x) or "no quantity"  # noqa: E731
    gone, new = [c for c in before if c not in after], [c for c in after if c not in before]
    design: list[str] = []
    record: list[str] = []

    def say(text: str, *children: str) -> None:
        (design if any((parent, c) in d.redesigned for c in children) else record).append(text)

    for child in new:
        swapped = next((g for g in gone if before[g]["item"] and before[g]["item"] == after[child]["item"]), None)
        if swapped:
            gone.remove(swapped)
            say(f"{swapped} replaced by {d.named(child)} (qty {amount(after[child])})", swapped, child)
        else:
            say(f"added {d.named(child)} (qty {amount(after[child])})", child)
    for child in gone:
        say(f"removed {d.named(child)}", child)
    for child, line in after.items():
        if child not in before:
            continue
        if amount(line) != amount(before[child]):
            say(f"{child} quantity {amount(before[child])} → {amount(line)}", child)
        elif before[child]["item"] and line["item"] != before[child]["item"]:
            say(f"{child} is now item {line['item'] or 'none'}", child)
    return design, record


def _bump_parents(d: Draft) -> None:
    """One new rev for each assembly whose BOM really changed, however many lines did.
    Filling in a first BOM, or correcting a record that was simply wrong, bumps nothing."""
    for parent, whys in d.bom_why.items():
        part, (design, record) = d.part(parent), _bom_differences(d, parent)
        items = [line["item"] for line in d.lines(parent) if line["item"]]
        if twice := next((i for i in items if items.count(i) > 1), None):
            raise ChangeRefused(f"BOM of {parent}: item {twice} would be on two lines")
        if not design and not record:
            continue
        text = "; ".join(design)
        fixed = f"BOM of {parent} corrected: {'; '.join(record)}" if record else ""
        if not d.base.lines_of(parent):
            n = len(d.lines(parent))
            d.phrases.append(f"BOM of {parent}: first {n} lines" if n > 1 else f"BOM of {parent}: {'; '.join(design + record)}")
        elif parent in d.bumped:
            pass  # the change gives it a new rev already
        elif not design:
            d.phrases.append(fixed)
            d.notice(f"{parent} keeps rev {part['rev'] or '(none)'}: this corrects the record, "
                     "not the design.")
        elif not part["rev"]:
            d.phrases += [f"BOM of {parent}: {text}", *([fixed] if fixed else [])]
            d.notice(f"{parent} has no rev recorded, so none was bumped.")
        else:
            why = "; ".join(dict.fromkeys(w for w in whys if w))
            d.new_rev(part, _next(part["rev"]), text[:1].upper() + text[1:], why)
            d.phrases[-1] += f": {text}"
            d.phrases += [fixed] if fixed else []


def _next(rev: str) -> str:
    try:
        return rules.next_rev(rev)
    except ValueError as exc:
        raise ChangeRefused(str(exc)) from exc


def _file_the_old_rev(d: Draft) -> None:
    """Archive files a newer one replaces. One with no replacement yet stays where it
    is, so nothing goes missing while the new drawing is on its way."""
    going_to = {f.path: f.to for f in d.files if f.action == "rename"}
    for number in sorted(d.bumped | d.reprinted):
        p = d.part(number)
        rev = p["rev"] if number in d.bumped else p["print_iteration"]
        current = [
            store.parse_file(going_to.get(f.path, f.path)) for f in d.base.files(number)
            if not f.archived and f.path not in d.archived
        ]
        mine = [f for f in current if f.number == number and rules.rev_key(f.rev or "")]
        ready = {f.ext for f in mine if _age(f) == _wanted(p, f)}
        waiting: list[str] = []
        for f in mine:
            if _age(f) >= _wanted(p, f):
                continue
            if f.ext in ready and f.path not in going_to.values():
                d.archive(f.path)
            else:
                waiting.append(f.name)
        if waiting:
            d.notice(f"{number}: still to come at rev {rev}: a new version of {', '.join(waiting)}.")
        elif not mine and rules.has_bom(p):
            d.notice(f"{number}: the rev {rev} drawing is still to come.")


def _age(f: store.PartFile) -> tuple:
    return rules.rev_key(f.rev or ""), int(f.print_iteration.rsplit(".", 1)[1]) if f.print_iteration else 0


def _wanted(p: dict, f: store.PartFile) -> tuple:
    """What a current file of this kind is at: the part's rev, and for print projects
    its print iteration."""
    it = p["print_iteration"].rsplit(".", 1)[-1] if f.print_iteration else ""
    return rules.rev_key(p["rev"]) or (0, 0), int(it) if it.isdigit() else 0


def _title(d: Draft, register: str, row: dict) -> str:
    if register == "bom":
        return f"{row['parent']} · {d.named(row['child'])}"
    if register in ("documents", "document_history"):
        return " ".join(x for x in (row["number"], row.get("title", "")) if x)
    if register == "builds":
        return f"{row['build_id']} · {d.named(row['product'])}"
    if register == "components":
        return f"{row['board']} · {row['component']}"
    name = d.named(row["part_number"])
    return f"{name} · {row['supplier']}" if register == "sources" else name


def _row_changes(d: Draft) -> tuple[list[RowChange], list[str]]:
    rows: list[RowChange] = []
    changed: list[str] = []
    for register in REGISTERS:
        now, before = d.tables[register], getattr(d.base, register)
        found: list[RowChange] = []

        def note(row: dict, change: str, was: dict, new: dict) -> None:
            fields = [FieldChange(name=k, before=was.get(k, ""), after=new.get(k, ""))
                      for k in REGISTERS[register][1] if was.get(k, "") != new.get(k, "")]
            found.append(RowChange(register_name=REGISTER_NAMES[register], title=_title(d, register, row),
                                   change=change, fields=fields))

        for row in now:
            was = d.was(row)
            if was is None:
                note(row, "added", {}, row)
            elif any(was.get(k, "") != row.get(k, "") for k in REGISTERS[register][1]):
                note(row, "changed", was, row)
        kept = {id(was) for row in now if (was := d.was(row)) is not None}
        for row in before:
            if id(row) not in kept:
                note(row, "removed", row, {})
        if found:
            changed.append(register)
            rows += found
    return rows, changed


def _summary(d: Draft) -> str:
    """One line for the whole change. New numbers, revs, BOMs and statuses always show;
    the rest only while there's room."""
    seen = list(dict.fromkeys(d.phrases))
    new = [s for s in seen if s.startswith("New ")]
    main = [s for s in seen if re.search(r" → |^BOM of | is now ", s) and s not in new]
    rest = [s for s in seen if s not in new and s not in main]
    if len(new) > 2:
        new = [f"New numbers {', '.join(d.issued)}"]
    shown = new + main
    shown += rest[:max(0, 3 - len(shown))]
    more = len(new) + len(main) + len(rest) - len(shown)
    return "; ".join(shown + ([f"and {more} more"] if more else [])) or "Update the engineering records"


def _finish(d: Draft) -> Plan:
    _bump_parents(d)
    _file_the_old_rev(d)

    for p in d.tables["parts"]:  # keep the folder column true for the parts in hand
        live = d.new_folders.get(p["part_number"]) or d.base.folders.get(p["part_number"])
        if live and d.was(p) != p:
            p["folder"] = live.removeprefix(f"{store.ENGINEERING}/") + "/"

    after = Records(root=d.base.root, **d.tables)
    already = set(register_errors(d.base))
    if new := [e for e in register_errors(after) if e not in already]:
        raise ChangeRefused("; ".join(new))
    for p in d.tables["parts"]:
        if d.was(p) is None and p["make_buy"] == "Modify" and not d.lines(p["part_number"]):
            d.notice(f"{p['part_number']} is a modified part: say which part it's made from.")

    if after.builds:
        try:
            for text in purchasing.moved(d.base, after):
                d.notice(text)
        except Exception:  # noqa: BLE001 - the lists follow from the records, not the other way round
            _log.exception("couldn't work out the shopping lists")
            d.notice("The shopping lists couldn't be worked out, so they aren't part of this change.")

    rows, changed = _row_changes(d)
    if not rows and not d.files:
        raise ChangeRefused("that's what the records already say, so there is nothing to change")
    preview = ChangePreview(summary=_summary(d), rows=rows, files=d.files, issued=d.issued, notices=d.notices)
    return Plan(preview=preview, after=after, changed=changed)


# ── Checking an approved change ─────────────────────────────────────


def _comparable(p: ChangePreview) -> str:
    """The rows and files, with issued numbers made neutral: another approval may have
    taken the provisional number since, which changes nothing about the request. Nor
    does another build having started the same run first."""
    neutral = {n: f"<new {i}>" for i, n in enumerate(p.issued)}
    body = p.model_dump(include={"rows", "files"})
    body["files"] = [f for f in body["files"] if not (f["action"] == "create_folder"
                                                      and f["path"].startswith(f"{store.RUNS_DIR}/"))]
    return json.dumps(_use_real_numbers(body, neutral), sort_keys=True)


def plan_approved(rec: Records, change: RecordChange, today: date) -> Plan:
    """The plan to carry out for an approved change. Refuses if the records have moved
    on, so nobody gets something other than what they approved."""
    try:
        again = plan(rec, change.steps, change.prepared_on)
    except ChangeRefused as exc:
        raise ChangeRefused(f"The records have changed since this was prepared: {exc}. "
                            "Ask the agent to prepare it again.") from exc
    if _comparable(again.preview) != _comparable(change.preview):
        raise ChangeRefused("The records have changed since this was prepared, so it would no longer do "
                            "what's shown. Ask the agent to prepare it again.")
    return again if today == change.prepared_on else plan(rec, change.steps, today)


def risk_of(steps: list[dict]) -> str:
    """Retiring a part is hard to notice and affects every design that uses it."""
    retires = any(s.get("op") == "set_status" and s.get("status") == "Obsolete" for s in steps)
    return "high" if retires else "medium"


def drawing_note(line: dict) -> bool:
    return line["notes"].startswith(DRAWING_SAYS)
