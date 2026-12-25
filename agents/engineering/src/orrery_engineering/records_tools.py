"""The agent's lookups over the engineering records: parts, BOMs, where-used, audit.

READ-ONLY (changes are prepared in change_tools.py). Each works only when the run may read the
Engineering files, which the backend decides (scope.folders)."""
from __future__ import annotations

from pathlib import Path

from pydantic_ai import Agent, RunContext

from orrery_lib import docstore
from orrery_lib.records import drawings, review, rules, store
from orrery_lib.records.audit import audit as run_audit
from orrery_lib.records.find import find

from .config import SKILLS_DIR

_MAX_ROWS = 300
_MAX_FINDINGS = 80


def records_for(ctx: RunContext) -> store.Records | str:
    """The records, or why they can't be read."""
    if store.ENGINEERING not in ctx.deps.scope.folders:
        return "The engineering records aren't available in this conversation."
    try:
        return store.load()
    except (store.NoRegisters, ValueError) as exc:
        return f"RECORDS UNAVAILABLE: {exc}."


def _drop_empty(row: dict) -> dict:
    return {k: v for k, v in row.items() if v not in ("", None, [])}


def _readable_file(ctx: RunContext, path: str, suffixes: tuple[str, ...]) -> Path | str:
    """`path` as a file this run may read, or why not."""
    if not path.lower().endswith(suffixes):
        return f"'{path}' isn't a {' or '.join(suffixes)} file."
    try:
        return ctx.deps.files.locate(path)
    except (FileNotFoundError, ValueError):
        return f"No file found at '{path}'."


def _both_names(rec: store.Records, line: dict) -> str:
    """A BOM line's note beside what the register says, so neither is taken as settled."""
    child = rec.by_number.get(line["child"], {})
    says = "; ".join(t for t in (child.get("description"), child.get("material_spec")) if t)
    return f"{line['notes']}. Register says '{says}'"


def register(agent: Agent) -> None:
    @agent.tool
    async def read_skill_file(ctx: RunContext, path: str = "SKILL.md") -> str:
        """Read a file of the engineering-records skill: 'SKILL.md' first, then the
        reference it points to (e.g. 'references/numbering.md') or a template. Needed
        in every reply that prepares a change to the records."""
        base = (SKILLS_DIR / "engineering-records").resolve()
        target = (base / path.strip().removeprefix("engineering-records/")).resolve()
        if base not in target.parents or not target.is_file():
            return f"No skill file '{path}'. Start with SKILL.md."
        ctx.deps.skill_read = True
        return target.read_text(encoding="utf-8")

    @agent.tool
    async def find_parts(
        ctx: RunContext,
        query: str,
        part_class: str | None = None,
        status: str | None = None,
        include_obsolete: bool = False,
    ) -> dict | str:
        """Find parts we already have, by number, keyword, or characteristics ("flat
        head screw M3 20 mm", "3.3 V regulator"). Use this BEFORE the web whenever
        someone needs a part. Returns:
        - `parts`: numbered parts, best match first (`matched` = how many of your
          words were found); `used_in` = assemblies that use it.
        - `on_boards`: components already on our circuit boards. Not numbered parts,
          but we've used them; `value`, `mpn`, and which board.
        - `datasheets`: passages from our own documents, with the part number if the
          file is in a part's folder. Useful for specs a description leaves out.
        Words are matched, not understood, so retry with other words (rod/pin,
        fastener/screw, LDO/regulator). An empty query with a `part_class` lists the
        whole class: 100 finished items, 200 subassemblies, 300 circuit boards, 400
        custom, 500 purchased, 700 labels, 800 software, 900 fixtures. `status`:
        Released (qualified), Prototype, Obsolete."""
        rec = records_for(ctx)
        if isinstance(rec, str):
            return rec
        found = find(rec, query, part_class=part_class, status=status,
                     include_obsolete=include_obsolete, limit=100 if not query.strip() else 20)
        out: dict = {
            "parts": [
                {**_drop_empty({k: v for k, v in h.part.items() if k != "folder"}),
                 "used_in": h.used_in, "matched": f"{h.matched} of {h.of}"}
                for h in found.parts
            ],
            "on_boards": [
                {**_drop_empty(vars(h.component)), "matched": f"{h.matched} of {h.of}"}
                for h in found.on_boards
            ],
        }
        if query.strip():
            owner = {folder: n for n, folder in rec.folders.items()}
            try:
                hits = docstore.search(query, k=6, functions=ctx.deps.scope.only_functions)
            except Exception as exc:  # noqa: BLE001 - the registers still answer
                out["datasheets"] = f"unavailable: {exc}"
            else:
                out["datasheets"] = [
                    _drop_empty({
                        "path": h.path, "text": h.text[:500], "relevance": round(h.score, 3),
                        "part_number": next((n for f, n in owner.items() if h.path.startswith(f + "/")), ""),
                    })
                    for h in hits
                ]
        return out

    @agent.tool
    async def get_part(ctx: RunContext, part_number: str) -> dict | str:
        """Everything recorded about one part: its register row, suppliers, rev
        history, where it's used, and the files in its folder (with the rev each
        file name carries). Compare the register's rev with the files' revs: when
        they differ, report both. `bom_notes` are notes on the BOM lines it's part of:
        if a drawing seems to name another part, size or material, tell the user."""
        rec = records_for(ctx)
        if isinstance(rec, str):
            return rec
        n = part_number.strip()
        part = rec.by_number.get(n)
        files = [
            _drop_empty({"path": f.path, "rev": f.print_iteration or f.rev, "archived": f.archived or None})
            for f in rec.files(n)
        ]
        if part is None:
            if n in rec.folders:
                return {"part_number": n, "in_register": False, "folder": rec.folders[n], "files": files}
            return f"{n} isn't in the register and has no folder. Try find_parts."
        return {
            **_drop_empty(part),
            "folder": rec.folders.get(n, "none on disk"),
            "used_in": sorted({line["parent"] for line in rec.used_in(n)}),
            "bom_notes": [
                f"BOM of {line['parent']}, line {line['child']}: {_both_names(rec, line)}"
                for line in rec.bom if line["notes"] and n in (line["parent"], line["child"])
            ],
            "sources": [_drop_empty(s) for s in rec.sources_of(n)],
            "on_hand": _drop_empty(rec.stock_of(n) or {}) or "never counted",
            "bought_ahead_for_this_board": [_drop_empty(c) for c in rec.components if c["board"] == n],
            "rev_history": [_drop_empty(h) for h in rec.history_of(n)],
            "files": files,
        }

    @agent.tool
    async def get_bom(ctx: RunContext, part_number: str, indented: bool = False) -> list[dict] | str:
        """The BOM of an assembly: its direct children, or with `indented` the full
        tree with a `level` on each line. Quantities are per one parent; AR = as
        required. A note "Drawing says '...'" means the drawing names that line
        differently: if it could be another part or size, tell the user."""
        rec = records_for(ctx)
        if isinstance(rec, str):
            return rec
        n = part_number.strip()
        if n not in rec.by_number:
            return f"{n} isn't in the register."
        lines = [line for line in rec.tree(n) if indented or line["level"] == 1]
        for line in lines:
            if line["notes"]:
                line["notes"] = _both_names(rec, {"child": line["part_number"], "notes": line["notes"]})
        return [_drop_empty(line) for line in lines] or f"{n} has no BOM recorded."

    @agent.tool
    async def where_used(ctx: RunContext, part_number: str) -> dict | str:
        """Every assembly that uses a part directly, and the top-level items it ends
        up in. Boards' own component lists aren't part of this; use find_parts."""
        rec = records_for(ctx)
        if isinstance(rec, str):
            return rec
        n = part_number.strip()
        if n not in rec.by_number:
            return f"{n} isn't in the register."

        def named(number: str) -> str:
            return f"{number} {rec.by_number.get(number, {}).get('description', '')}".strip()

        return {
            "direct": [
                _drop_empty({"parent": named(line["parent"]), "qty": line["qty"], "unit": line["unit"]})
                for line in rec.used_in(n)
            ],
            "top_level": [named(t) for t in rec.top_items(n)],
        }

    @agent.tool
    async def next_free(ctx: RunContext, part_class: str) -> str:
        """The number the next part in a class would get (100, 200, 300, 400, 500,
        700, 800, 900). Advisory: it isn't reserved."""
        rec = records_for(ctx)
        if isinstance(rec, str):
            return rec
        try:
            return rules.next_number(part_class.strip(), rec.taken)
        except ValueError as exc:
            return str(exc)

    @agent.tool
    async def audit(ctx: RunContext, part_numbers: list[str] | None = None) -> dict | str:
        """Check that the registers, BOMs and part folders agree. Give part numbers to
        check just those, or none to check everything. Findings are worst first; the
        check IDs are explained in the skill's references/consistency-checks.md.
        Summarize for the reader; don't recite a long list."""
        rec = records_for(ctx)
        if isinstance(rec, str):
            return rec
        found = run_audit(rec, {n.strip() for n in part_numbers} if part_numbers else None)
        counts = {s: sum(f.severity == s for f in found) for s in ("error", "warning", "info")}
        return {
            "counts": counts,
            "findings": [_drop_empty(vars(f)) for f in found[:_MAX_FINDINGS]],
            "left_out": max(0, len(found) - _MAX_FINDINGS),
        }

    @agent.tool
    async def review_list(ctx: RunContext, part_number: str | None = None) -> dict | str:
        """What's left to go through to bring the records up to date with the user.
        Without a part number: progress for each finished item. With one: its assemblies
        in working order (innermost first), and for each the lines not yet confirmed and
        the open points. `checked` is the day the user last confirmed a record, so this
        is also where to pick up after a break."""
        rec = records_for(ctx)
        if isinstance(rec, str):
            return rec
        if not part_number:
            return review.overview(rec)
        n = part_number.strip()
        return review.product(rec, n) if n in rec.by_number else f"{n} isn't in the register."

    @agent.tool
    async def check_drawing(ctx: RunContext, part_number: str) -> dict | str:
        """Compare an assembly's current drawing with its BOM: parts, items, quantities
        and names that differ, and whether the drawing is behind the register's rev. Use
        it whenever a drawing has been uploaded; don't compare by eye."""
        rec = records_for(ctx)
        if isinstance(rec, str):
            return rec
        n = part_number.strip()
        if n not in rec.by_number:
            return f"{n} isn't in the register."
        check = drawings.compare(rec, n)
        if check is None:
            return f"{n} has no drawing (.pptx named {n}_<rev>_...) in its folder."
        out = _drop_empty(vars(check)) | {"register_rev": rec.by_number[n]["rev"]}
        return out if check.differences or check.problem else out | {"result": "the parts list matches the BOM"}

    @agent.tool
    async def read_table(ctx: RunContext, path: str, sheet: str | None = None) -> dict | str:
        """The rows of a .csv, or of one sheet of an .xlsx (the first unless `sheet`
        names another). For registers and BOMs prefer the record tools."""
        import csv

        import openpyxl

        full = _readable_file(ctx, path, (".csv", ".xlsx"))
        if isinstance(full, str):
            return full
        try:
            if full.suffix.lower() == ".csv":
                sheets = None
                with full.open(encoding="utf-8-sig", errors="replace", newline="") as f:
                    rows = [r for _, r in zip(range(_MAX_ROWS + 1), csv.reader(f))]
            else:
                wb = openpyxl.load_workbook(full, read_only=True, data_only=True)
                sheets = wb.sheetnames
                if sheet and sheet not in sheets:
                    return f"No sheet '{sheet}'. Sheets: {', '.join(sheets)}"
                values = wb[sheet or sheets[0]].iter_rows(values_only=True)
                rows = [["" if c is None else str(c) for c in r]
                        for _, r in zip(range(_MAX_ROWS + 1), values)]
                wb.close()
        except Exception as exc:  # noqa: BLE001 - surfaced to the model
            return f"COULDN'T READ '{path}': {exc}"
        return _drop_empty({"sheets": sheets, "rows": [r for r in rows[:_MAX_ROWS] if any(r)],
                            "note": f"only the first {_MAX_ROWS} rows" if len(rows) > _MAX_ROWS else ""})

    @agent.tool
    async def read_drawing(ctx: RunContext, path: str) -> dict | str:
        """The parts list tables and the text (title block, notes) of an assembly
        drawing kept as a .pptx. The picture itself can't be read."""
        full = _readable_file(ctx, path, (".pptx",))
        if isinstance(full, str):
            return full
        try:
            d = drawings.read(full)
        except Exception as exc:  # noqa: BLE001 - surfaced to the model
            return f"COULDN'T READ '{path}': {exc}"
        return {"tables": d.tables, "text": d.text}
