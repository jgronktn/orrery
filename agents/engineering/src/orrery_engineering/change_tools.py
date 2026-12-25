"""The agent's tools for changing the engineering records.

They change nothing. Each adds a step to this run's one change and returns what it
would do; `service.py` hands the finished change to the backend as a proposal, and only
an admin's approval makes it (`orrery_backend.engineering.records`). They refuse until
the agent has read the skill in the same run, so it works from the rules, not memory."""
from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.tools import ToolDefinition

from orrery_lib.records import store
from orrery_lib.records.changes import ChangePreview, ChangeRefused, plan, with_numbers
from orrery_lib.records.find import find

from .records_tools import records_for


class BomLine(BaseModel):
    """One line to add or change. Leave out what stays as it is."""

    child: str = Field(description="part number on the line")
    qty: str = Field("", description="how much one assembly takes: a number, or 'AR' (as required; set_estimate then "
                     "says roughly how much, for purchasing)")
    unit: str = Field("", description="'mm', 'm', 'g', 'mL'…, whenever it's measured, not counted (90 mm of wire)")
    item: str = Field("", description="balloon number on the drawing; a new line gets the next one")
    replaces: str = Field("", description="part number this one takes the place of; keeps its item and quantity")
    notes: str | None = None


class Rename(BaseModel):
    file: str = Field(description="current file name")
    new_name: str = Field(description="<part number>_<rev>_<name>.<ext>")


async def ready(ctx: RunContext, tool: ToolDefinition) -> ToolDefinition | None:
    """Offer these only where a change can go somewhere."""
    return tool if ctx.deps.can_change_records and store.ENGINEERING in ctx.deps.scope.folders else None


_READ_FIRST = ("REFUSED: read the rules first. Call read_skill_file('SKILL.md') and the reference it gives for this "
               "task, then call this again. Nothing has been prepared yet.")
_ABOUT_RECORDS = re.compile(r"\bBOM\b|\bapproval\b|\bchange\b|\bregister\b|\d{3}-\d{5}|\bB-\d{4}")
_CLAIM = re.compile(
    r"\b(I've|I have|now|all)\s+(\w+\s+)?(prepared|staged|queued|submitted|amended|updated|added|replaced)\b"
    r"|\b(I've|I have)\s+(\w+\s+)?(planned|recorded|cancelled|counted)\b"
    r"|\bprepared (the|a|an|and)\b|\bis (now )?(prepared|staged|queued|waiting for)\b", re.I)


def _waiting(ctx: RunContext) -> list[dict]:
    """This conversation's changes still waiting for approval, but for one being replaced."""
    return [c for c in ctx.deps.record_changes
            if c["status"] == "waiting for approval" and c["change_id"] != ctx.deps.replaces]


def stage(ctx: RunContext, *steps: dict) -> dict | str:
    """For every tool that prepares a change (build_tools.py too): add steps to this run's change, all or none, and show the change so far."""
    deps = ctx.deps
    if not deps.skill_read:
        return _READ_FIRST
    rec = records_for(ctx)
    if isinstance(rec, str):
        return rec
    try:
        p = plan(rec, [*deps.record_steps, *steps], date.today())
    except ChangeRefused as exc:
        text = f"REFUSED: {exc}. This step was not added."
        for c in _waiting(ctx):
            if mine := [n for n in c.get("numbers_issued", []) if n in str(exc)]:
                text += (f" {mine[0]} comes from change {c['change_id']}, still waiting for approval: call "
                         "replace_pending_change with it first, then add this step to it.")
        return text
    about = p.preview.about()
    for c in _waiting(ctx):
        if both := about & ChangePreview.model_validate(c["preview"]).about():
            return (f"REFUSED: {', '.join(sorted(both))} is already in change {c['change_id']} ({c['summary']}), still "
                    "waiting for approval. Call replace_pending_change with it first, then add this step, so one "
                    "approval covers both. This step was not added.")
    deps.record_steps = with_numbers([*deps.record_steps, *steps], p)
    deps.record_preview = p.preview
    return _shown(p.preview)


def _shown(p: ChangePreview) -> dict:
    out = {"change_so_far": p.lines(), "numbers_provisional_until_approved": p.issued, "tell_the_user": p.notices}
    return {k: v for k, v in out.items() if v}


def step_of(op: str, **args) -> dict:
    """A step holding only what was given."""
    return {"op": op, **{k: v for k, v in args.items() if v not in (None, "", [])}}


def register(agent: Agent) -> None:
    @agent.output_validator
    async def no_empty_claims(ctx: RunContext, answer: str) -> str:
        """Send back, once, an answer that says a change was prepared when none was."""
        deps = ctx.deps
        if (deps.can_change_records and not deps.record_steps and not deps.sent_back
                and _ABOUT_RECORDS.search(answer) and _CLAIM.search(answer)):
            deps.sent_back = True
            raise ModelRetry(
                "Your answer reads as if you prepared or updated a change to the records, but no change tool succeeded "
                "in this reply, so nothing was sent for approval. If the user asked for a change, make it now with "
                "the tools (replace_pending_change first if one is waiting). Then write your whole answer again, "
                "saying only what the tools returned. If you only described an earlier change or another tool's "
                "result, repeat your answer as it was.")
        return answer

    @agent.tool(prepare=ready)
    async def issue_part_number(
        ctx: RunContext, part_class: str, description: str, make_buy: Literal["Make", "Buy", "Modify"],
        short_name: str = "", material_spec: str = "", manufacturer: str = "", manufacturer_pn: str = "",
        printed: bool = False, notes: str = "", existing_folder: str = "",
    ) -> dict | str:
        """Add a new part: next number in the class, a parts master row, a folder.
        Call find_parts first and offer what we already have. `short_name` names the
        folder ("pump-housing"). `printed`: 3D printed, so it gets a print iteration.
        `existing_folder`: register a part folder that has no row, by its number.
        Later steps in this change can use the number it returns."""
        rec = records_for(ctx)
        out = stage(ctx, step_of(
            "issue_part_number", part_class=part_class, description=description, make_buy=make_buy,
            short_name=short_name, material_spec=material_spec, manufacturer=manufacturer,
            manufacturer_pn=manufacturer_pn, printed=printed or None, notes=notes, existing_folder=existing_folder))
        if isinstance(out, dict) and not isinstance(rec, str):
            alike = find(rec, f"{description} {manufacturer_pn}", part_class=part_class, limit=4).parts
            if alike:
                out["similar_parts_we_have"] = [
                    f"{h.part['part_number']} {h.part['description']} {h.part['material_spec']}".strip() for h in alike]
        return out

    @agent.tool(prepare=ready)
    async def update_part(
        ctx: RunContext, part_number: str, description: str | None = None,
        make_buy: Literal["Make", "Buy", "Modify"] | None = None, material_spec: str | None = None,
        manufacturer: str | None = None, manufacturer_pn: str | None = None,
        print_iteration: str | None = None, notes: str | None = None, correction: bool = False,
    ) -> dict | str:
        """Change a part's row, giving only the fields that change. Blanks can always be
        filled in. A new material on a made part is a new rev, so call bump_rev first.
        `correction`: the record was simply wrong and the part itself hasn't changed."""
        fields = {"description": description, "make_buy": make_buy, "material_spec": material_spec,
                  "manufacturer": manufacturer, "manufacturer_pn": manufacturer_pn,
                  "print_iteration": print_iteration, "notes": notes}
        return stage(ctx, {"op": "update_part", "part_number": part_number, "correction": correction,
                            **{k: v for k, v in fields.items() if v is not None}})

    @agent.tool(prepare=ready)
    async def bump_rev(
        ctx: RunContext, part_number: str, what_changed: str, why: str = "",
        kind: Literal["design", "print"] = "design", to_rev: str = "",
    ) -> dict | str:
        """Give a part its next rev (X0 to X1, A to B) and add the rev history row. The
        new files don't have to exist yet: the old ones then stay where they are and the
        part is listed as waiting for its drawing. A file is archived only when its
        replacement is already in the folder; the result says so. `kind` 'print': only the
        print settings changed. `to_rev` only if the user says it's already further on
        than the next rev. Don't call this for an assembly whose BOM you're changing:
        change_bom does it. Also records a first rev (X0) for a part that has none."""
        return stage(ctx, step_of("bump_rev", part_number=part_number, what_changed=what_changed, why=why,
                                 kind=kind, to_rev=to_rev))

    @agent.tool(prepare=ready)
    async def set_status(
        ctx: RunContext, part_number: str, status: Literal["Prototype", "Released", "Obsolete"], why: str = "",
    ) -> dict | str:
        """Change a part's status. Released means qualified for reuse, and moves a made
        part from X revs to A; a bought part (500) has no rev. Obsolete retires it: take
        it off every BOM first."""
        return stage(ctx, step_of("set_status", part_number=part_number, status=status, why=why))

    @agent.tool(prepare=ready)
    async def change_bom(
        ctx: RunContext, parent: str, lines: list[BomLine] | None = None, remove: list[str] | None = None,
        why: str = "", correction: bool = False,
    ) -> dict | str:
        """Add, change or remove lines of an assembly's BOM. The assembly gets one new
        rev and a history row, however many lines change; a new assembly's first BOM
        gives it none. `correction`: the assembly itself hasn't changed and the record
        was wrong (for example the import picked up a wrong number), so these lines don't
        change its rev. If you can't tell which it is, ask. When an assembly needs both,
        call this twice in the same change: once for the corrections, once for the rest.
        `why`: why the design changed, in the user's words, for the rev history. Leave it
        out if they didn't say, or when you're only adjusting a waiting change."""
        steps = [step_of("remove_bom_line", parent=parent, child=c, why=why, correction=correction or None)
                 for c in remove or []]
        for line in lines or []:
            step = step_of("set_bom_line", parent=parent, why=why, correction=correction or None,
                         **line.model_dump(exclude={"notes"}))
            steps.append(step if line.notes is None else step | {"notes": line.notes})
        return stage(ctx, *steps) if steps else "Say which lines to add, change or remove."

    @agent.tool(prepare=ready)
    async def set_source(
        ctx: RunContext, part_number: str, supplier: str, supplier_order_number: str | None = None,
        link: str | None = None, pack_price: str | None = None, pack_qty: str | None = None,
        minimum_order: str | None = None, lead_time: str | None = None, preferred: bool | None = None,
        corrected_name: str = "",
    ) -> dict | str:
        """Add or update one supplier of a part, giving only what changes. The unit price
        is worked out from the pack price and quantity. Only record a price the user or
        a cited page gave you. `pack_qty`: pieces, or with a unit when it's sold by length,
        volume or weight ("100 ft", "50 mL"). A board bought assembled: the price of one
        board, pack_qty "1". `corrected_name`: the right spelling, when the register
        has the supplier's name wrong; `supplier` is then the name as it's recorded."""
        return stage(ctx, step_of(
            "set_source", part_number=part_number, supplier=supplier, supplier_order_number=supplier_order_number,
            link=link, pack_price=pack_price, pack_qty=pack_qty, minimum_order=minimum_order, lead_time=lead_time,
            corrected_name=corrected_name)
            | ({} if preferred is None else {"preferred": preferred}))

    @agent.tool(prepare=ready)
    async def set_history(
        ctx: RunContext, part_number: str, to_rev: str, what_changed: str = "", why: str = "",
        from_rev: str = "", on: str = "", belongs_to: str = "",
    ) -> dict | str:
        """Fill in or correct a rev history row for a rev the part already has. Changes
        no rev. `on`: the date it happened (YYYY-MM-DD), if known. `belongs_to`: the row
        is about this other part; move it there."""
        return stage(ctx, step_of("set_history", part_number=part_number, to_rev=to_rev, what_changed=what_changed,
                                 why=why, from_rev=from_rev, on=on, belongs_to=belongs_to))

    @agent.tool(prepare=ready)
    async def mark_checked(ctx: RunContext, part_numbers: list[str]) -> dict | str:
        """Record that the user confirmed these records are right today: the part's row
        and, for an assembly, its BOM. Only what they went through and confirmed. Clears
        the "Drawing says" notes on those BOMs."""
        return stage(ctx, {"op": "mark_checked", "part_numbers": part_numbers})

    @agent.tool(prepare=ready)
    async def issue_document_number(
        ctx: RunContext,
        doc_type: Literal["PRD", "SRS", "SPEC", "API", "EVTP", "SOW", "REG", "PROC", "LOG", "TMPL"],
        scope: str, title: str, location: str = "", rev: str = "0.1", status: str = "Draft", notes: str = "",
    ) -> dict | str:
        """Register a document under the next number of its type. For one that's already
        written, find the file first and give its path; if you can't find it, ask, and
        don't register it. `scope`: SYS, or a short product code. `location`: its path in
        the engineering folder, or a link."""
        return stage(ctx, step_of("issue_document_number", doc_type=doc_type, scope=scope, title=title,
                                 location=location, rev=rev, status=status, notes=notes))

    @agent.tool(prepare=ready)
    async def update_document(
        ctx: RunContext, number: str, rev: str = "", what_changed: str = "", why: str = "", status: str = "",
        title: str = "", location: str = "", notes: str | None = None,
    ) -> dict | str:
        """Update a registered document's row. A new rev needs what changed, and adds a
        row to the document history. The document itself isn't touched."""
        step = step_of("update_document", number=number, rev=rev, what_changed=what_changed, why=why, status=status,
                     title=title, location=location)
        return stage(ctx, step if notes is None else step | {"notes": notes})

    @agent.tool(prepare=ready)
    async def tidy_folder(
        ctx: RunContext, part_number: str, renames: list[Rename] | None = None, archive: list[str] | None = None,
    ) -> dict | str:
        """Rename files in a part's folder to follow the naming rules, and move superseded
        ones to its archive/. With neither, creates the folder of a part that has none.
        Nothing is ever deleted."""
        return stage(ctx, step_of("tidy_folder", part_number=part_number, archive=archive,
                                 renames=[r.model_dump() for r in renames or []]))

    @agent.tool(prepare=ready)
    async def replace_pending_change(ctx: RunContext, change_id: str, keep_steps: bool = True) -> dict | str:
        """Start this change from one of this conversation's that is still waiting for
        approval, to add to it or correct it. The new one takes its place in the queue.
        Call it before any other change tool, then add only what's different: a line set
        again takes the new values. `keep_steps` false: start again empty."""
        deps = ctx.deps
        if not deps.skill_read:
            return _READ_FIRST
        if deps.record_steps:
            return "REFUSED: this has to come before the other steps. Call drop_change, then this."
        old = next((c for c in _waiting(ctx) if c["change_id"] == change_id.strip()), None)
        if old is None:
            return "REFUSED: no change with that ID is waiting for approval in this conversation."
        deps.replaces = old["change_id"]
        if not keep_steps:
            return "Starting again empty. Add the steps it should have."
        out = stage(ctx, *[dict(s) for s in old["steps"]])
        if isinstance(out, str):
            out += f" Its steps were: {old['steps']}. Add again the ones that still apply."
        return out

    @agent.tool(prepare=ready)
    async def drop_change(ctx: RunContext) -> str:
        """Discard every step added in this reply, so nothing is sent for approval."""
        deps = ctx.deps
        deps.record_steps.clear()
        deps.record_preview = deps.replaces = None
        return "Dropped. Nothing will be sent for approval unless you add steps again."


def context(changes: list[dict]) -> str:
    """What the model is told about this conversation's earlier record changes."""
    if not changes:
        return ""
    lines = ["[Record changes from this conversation, oldest first. This is their real status.]"]
    for c in changes:
        line = f"- {c['change_id']}: {c['status'].upper()}. {c['summary']}"
        if c.get("numbers_issued"):
            final = "" if c["status"] == "made" else " (provisional)"
            line += f". Numbers: {', '.join(c['numbers_issued'])}{final}"
        if c.get("why_it_failed"):
            line += f". {c['why_it_failed']}"
        if c.get("found_afterwards"):
            line += f". The check afterwards found: {'; '.join(c['found_afterwards'])}"
        lines.append(line)
    return "\n".join(lines) + "\n\n"
