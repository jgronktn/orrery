"""The agent's tools for planning builds and buying for them.

Two look things up: what's planned, and what a build takes, costs and still needs. The
rest prepare a change, under the same rules as change_tools.py."""
from __future__ import annotations

from datetime import date
from typing import Annotated

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext

from orrery_lib.records import build_files, store
from orrery_lib.records.purchasing import Demand, Spares, plans, shopping

from .change_tools import ready, stage, step_of
from .records_tools import records_for

_SPARES = "what the USER said: '10%', '2 units' or 'none'. If they haven't said, ask them; never fill it in yourself"


class PartSpares(BaseModel):
    part_number: str
    spares: str = Field(description="extra pieces ('20') or a percentage ('15%') of this one part, or 'none'")


class WhatIf(BaseModel):
    product: str = Field(description="part number of the assembly to build")
    qty: int = Field(ge=1)
    spares: str = Field(description=_SPARES)
    part_spares: list[PartSpares] = Field(default=[], description="parts that get different spares")


class Count(BaseModel):
    part_number: str
    qty: str = Field(description="pieces, or an amount with its unit ('30 ft'). Packs: work out the pieces")
    received: bool = Field(False, description="this arrived and adds to the count, instead of being the new count")
    notes: str | None = None


def _what_if(rec: store.Records, asked: list[WhatIf]) -> dict | str:
    demands: list[Demand] = []
    for w in asked:
        n = w.product.strip()
        if n not in rec.by_number:
            return f"{n} isn't in the register."
        if not rec.lines_of(n):
            return f"{n} has no BOM recorded, so there's nothing to work out."
        try:
            spares = Spares.read("; ".join([w.spares, *(f"{p.part_number}: {p.spares}" for p in w.part_spares)]))
        except ValueError as exc:
            return f"REFUSED: {exc}. Ask the user how many spares to include."
        name = f"{w.qty} x {n}"
        demands.append(Demand(name if all(d.name != name for d in demands) else f"{name} ({len(demands) + 1})",
                              n, w.qty, spares))
    planned, stock = plans(rec)
    out = build_files.told(None, shopping(rec, demands, stock))
    if planned and rec.on_hand:
        out["stock_already_set_aside_for"] = [g.name for g, _ in planned]
    return {"what_if": "nothing is saved"} | out


def register(agent: Agent) -> None:
    @agent.tool
    async def get_builds(ctx: RunContext, name: str = "") -> dict | str:
        """The builds: planned and cancelled ones, their quantities, spares and runs, with
        a one-line total for each shopping list. `name`: a build ID, a run, or a product's
        part number, to see only those. Also everything counted in stock, and what's left
        of components bought ahead for our boards, when `name` is empty."""
        rec = records_for(ctx)
        if isinstance(rec, str):
            return rec
        want = name.strip().lower()
        builds = [b for b in rec.builds if not want or want in (b["build_id"].lower(), b["run"].lower(), b["product"])]
        if want and not builds:
            return f"No build matches '{name}'. Call this without a name to see them all."
        shown = {b["run"] or b["build_id"] for b in builds}

        def named(number: str) -> str:
            return f"{number} {rec.by_number.get(number, {}).get('description', '')}".strip()

        out = {
            "builds": [{k: v for k, v in (b | {"product": named(b["product"])}).items() if v} for b in builds],
            "shopping_lists": [{"for": g.name, "total": s.summary, "file": f"{g.folder}/{store.SHOPPING_LIST}"}
                               for g, s in plans(rec)[0] if g.name in shown],
        }
        if not want:
            out["on_hand"] = [f"{named(s['part_number'])}: {s['qty']} {s['unit']}".rstrip() + f", counted {s['counted']}"
                              + (f" ({s['notes']})" if s["notes"] else "") for s in rec.on_hand]
            out["board_components"] = [f"{c['component']} for {named(c['board'])}: {c['qty_left']} left of {c['qty_bought']} "
                                       f"bought {c['bought']}" for c in rec.components]
        return {k: v for k, v in out.items() if v} or "No builds are planned and no stock is counted yet."

    @agent.tool
    async def shopping_list(ctx: RunContext, name: str = "", what_if: list[WhatIf] | None = None) -> dict | str:
        """What a build takes and costs, what's in stock, and what to buy and make for it.
        Use this for any "how many", "what would it cost" or "what do I need" question;
        never multiply a BOM out yourself. Give `name` (a build ID or run) for something
        planned, or `what_if` for something that isn't: nothing is saved and no approval
        is needed. Several `what_if` entries are bought together, with shared parts
        added up once; to compare quantities, call this once for each.
        `material_in_one_unit` is the material in one finished unit; `to_spend` is what
        has to be spent now, in whole packs and after stock. When `missing_information`
        isn't empty, both are too low: say so, and what's missing. Printing material
        isn't included."""
        rec = records_for(ctx)
        if isinstance(rec, str):
            return rec
        if what_if:
            return _what_if(rec, what_if)
        want = name.strip().lower()
        for g, s in plans(rec)[0]:
            if want and (want == g.name.lower() or want in (b["build_id"].lower() for b in g.builds)):
                return build_files.told(g, s)
        return (f"Nothing planned is called '{name}'. " if want else "Say which build or run. ") + "get_builds lists them."

    @agent.tool(prepare=ready)
    async def plan_build(
        ctx: RunContext, product: str, qty: int, spares: Annotated[str, Field(description=_SPARES)],
        part_spares: list[PartSpares] | None = None, run: str = "", month: str = "", purpose: str = "", notes: str = "",
    ) -> dict | str:
        """Plan a build: gives it the next build ID, a folder, and a shopping list that
        follows the BOMs until the build is opened. `run`: builds bought for together
        share a run; give a short name ("january sensors") or an existing run's.
        `month`: when it's planned for (YYYY-MM), if they said."""
        return stage(ctx, step_of(
            "plan_build", product=product, qty=str(qty), spares=spares, run=run,
            part_spares=[p.model_dump() for p in part_spares or []],
            month=month or date.today().isoformat()[:7], purpose=purpose, notes=notes))

    @agent.tool(prepare=ready)
    async def change_build(
        ctx: RunContext, build_id: str, qty: int | None = None, spares: str = "",
        part_spares: list[PartSpares] | None = None, run: str = "", leave_run: bool = False,
        purpose: str | None = None, notes: str | None = None, cancel: bool = False, why: str = "",
    ) -> dict | str:
        """Change a planned build, giving only what changes, or `cancel` it. Its ID is
        kept and never used again. `run`: buy for it together with another build's run;
        `leave_run`: on its own again. `part_spares` changes only those parts; `spares`
        starts all of them over."""
        step = step_of("change_build", build_id=build_id, qty=None if qty is None else str(qty), spares=spares, run=run,
                       part_spares=[p.model_dump() for p in part_spares or []], leave_run=leave_run or None,
                       cancel=cancel or None, why=why)
        return stage(ctx, step | {k: v for k, v in (("purpose", purpose), ("notes", notes)) if v is not None})

    @agent.tool(prepare=ready)
    async def set_on_hand(ctx: RunContext, counts: list[Count]) -> dict | str:
        """Record how much of each part is in stock, so the shopping lists leave it out.
        All of one count in a single call. A finished subassembly can be counted too: its
        parts are then not bought. `get_part` shows a pack's size when they count packs."""
        return stage(ctx, {"op": "set_on_hand", "counts": [c.model_dump(exclude_none=True) for c in counts]})

    @agent.tool(prepare=ready)
    async def buy_board_component(
        ctx: RunContext, board: str, component: str, qty: int, paid: str = "", supplier: str = "",
        supplier_order_number: str = "", per_board: int | None = None, bought: str = "", notes: str = "",
    ) -> dict | str:
        """Record components the user bought ahead for one of our circuit boards and paid
        for separately from the assembled board. Their cost is added to that board's.
        `board`: the board that arrives with components on it, not an assembly built from
        it. `component`: manufacturer part number, or the supplier's. `paid`: the total for
        all of them. `per_board`: only when the board's component list doesn't have it.
        `bought`: YYYY-MM-DD, today if left out."""
        return stage(ctx, step_of(
            "buy_board_component", board=board, component=component, qty=str(qty), paid=paid, supplier=supplier,
            supplier_order_number=supplier_order_number, per_board=None if per_board is None else str(per_board),
            bought=bought, notes=notes))

    @agent.tool(prepare=ready)
    async def count_board_component(ctx: RunContext, board: str, component: str, left: int) -> dict | str:
        """Record how many of a component bought ahead for a board are left, for example
        after boards were assembled with them."""
        return stage(ctx, step_of("count_board_component", board=board, component=component, left=str(left)))

    @agent.tool(prepare=ready)
    async def set_estimate(ctx: RunContext, parent: str, child: str, estimate: str) -> dict | str:
        """Record roughly how much one assembly takes of a part its BOM lists "as
        required" (glue, tape), like "2 mL", so it can be bought and costed. Not a design
        change: no new rev. The user gives the amount."""
        return stage(ctx, step_of("set_estimate", parent=parent, child=child, estimate=estimate))
