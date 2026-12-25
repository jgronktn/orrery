"""What it takes to build something: quantities through the BOM tree, less what's in
stock, as lists of what to buy and what to make, with costs. Worked out fresh from the
registers every time, for planned builds and for "what if" questions alike.

Nothing is guessed. A price, supplier or quantity that isn't recorded is listed under
`missing`, and the totals then say they're incomplete."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from fractions import Fraction

from . import rules, units
from .store import RUNS_DIR, Records
from .units import money, show

_ZERO = Fraction(0)


# ── Spares ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Spares:
    """How many extra to allow for: "10%", "2 units" (enough for two more) or "none",
    and other amounts for particular parts: {"500-00004": "20"} or "20%"."""

    default: str = "none"
    by_part: tuple[tuple[str, str], ...] = ()

    @classmethod
    def read(cls, text: str) -> Spares:
        """From the builds register: "10%; 500-00004: 20". Raises ValueError."""
        first, *rest = [t.strip() for t in (text or "none").split(";") if t.strip()] or ["none"]
        pairs = []
        for item in rest:
            number, _, extra = (t.strip() for t in item.partition(":"))
            if not rules.is_part_number(number) or not re.fullmatch(r"\d+(\.\d+)?\s*%?", extra):
                raise ValueError(f"'{item}' isn't spares for a part, like 500-00001: 20 or 500-00001: 5%")
            pairs.append((number, extra.replace(" ", "")))
        return cls(_default(first), tuple(sorted(pairs)))

    def __str__(self) -> str:
        return "; ".join([self.default, *(f"{n}: {extra}" for n, extra in self.by_part)])

    def add_to(self, part_number: str, need: Fraction, build_qty: int) -> Fraction:
        extra = dict(self.by_part).get(part_number)
        if extra and not extra.endswith("%"):
            return need + Fraction(extra)
        if extra or self.default.endswith("%"):
            return need * (1 + Fraction((extra or self.default).rstrip("%")) / 100)
        if self.default != "none":
            return need * Fraction(build_qty + int(self.default.split()[0]), build_qty)
        return need


def _default(text: str) -> str:
    t = text.lower().strip()
    if t in ("none", "no", "0", "0%", "no spares"):
        return "none"
    if m := re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:%|percent)", t):
        return f"{m[1]}%"
    if m := re.fullmatch(r"(\d+)\s*(?:extra\s+)?(?:units?|sets?)?", t):
        return f"{int(m[1])} unit{'' if int(m[1]) == 1 else 's'}"
    raise ValueError(f"'{text}' isn't an amount of spares: say a percentage (10%), a number of extra units "
                     "(2 units), or none")


# ── What's asked for ────────────────────────────────────────────────


@dataclass(frozen=True)
class Demand:
    name: str  # a build ID, or whatever a what-if is called
    product: str
    qty: int
    spares: Spares = Spares()


@dataclass
class Group:
    """Builds bought for together: a run, or one build on its own."""

    name: str
    folder: str
    builds: list[dict]

    @property
    def demands(self) -> list[Demand]:
        return [Demand(b["build_id"], b["product"], int(b["qty_planned"]), Spares.read(b["spares"]))
                for b in self.builds]


def groups(rec: Records) -> list[Group]:
    """The planned builds, in the order they get first call on what's in stock."""
    found: dict[str, Group] = {}
    for b in sorted(rec.builds, key=lambda b: b["build_id"]):
        if b["status"] == "Planned":
            name = b["run"] or b["build_id"]
            folder = f"{RUNS_DIR}/{b['run']}" if b["run"] else f"engineering/{b['folder']}"
            found.setdefault(name, Group(name, folder, [])).builds.append(b)
    return list(found.values())


# ── The answer ──────────────────────────────────────────────────────


@dataclass
class Item:
    """One part, however many places in the BOMs it's used."""

    kind: str  # buy, make, or component (bought ahead for a board)
    part_number: str
    description: str
    unit: str = ""
    per_unit: dict[str, Fraction] = field(default_factory=dict)  # by build
    needed: Fraction | None = None
    with_spares: Fraction | None = None
    on_hand: Fraction | None = None  # not spoken for by an earlier build; None if never counted
    to_get: Fraction | None = None
    packs: int | None = None
    pack: str = ""
    pack_price: Fraction | None = None
    unit_cost: Fraction | None = None
    cost: Fraction | None = None
    supplier: str = ""
    order_number: str = ""
    link: str = ""
    notes: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


@dataclass
class Shopping:
    demands: list[Demand]
    items: list[Item]
    unit_costs: dict[str, Fraction]  # material in one finished unit, by build
    missing: list[str]  # what's not recorded, part by part
    notes: list[str]

    def of(self, kind: str) -> list[Item]:
        return [i for i in self.items if i.kind == kind]

    @property
    def to_spend(self) -> Fraction:
        return sum((i.cost for i in self.items if i.cost), _ZERO)

    @property
    def summary(self) -> str:
        buying = sum(1 for i in self.items if i.kind != "make" and i.to_get)
        return f"{_things(buying)} to buy, {self.total}"

    @property
    def total(self) -> str:
        """What there is to spend, never without saying when it's incomplete."""
        return money(self.to_spend) + (
            f" so far, with {_things(len(self.missing))} still missing" if self.missing else "")


def _things(n: int) -> str:
    return f"{n} thing" if n == 1 else f"{n} things"


class Stock:
    """What's on the shelf, handed out in turn, so two builds never count the same part."""

    def __init__(self, rec: Records) -> None:
        self._left = {s["part_number"]: got for s in rec.on_hand if (got := units.amount(s["qty"], s["unit"]))}
        self.components: dict[tuple[str, str], Fraction] = defaultdict(Fraction)
        for c in rec.components:
            if got := units.parse(c["qty_left"]):
                self.components[c["board"], c["component"]] += got[0]

    def left(self, number: str, unit: str) -> Fraction | None:
        """None if it was never counted. Raises ValueError if it was counted in a unit
        that says nothing about how it's used."""
        if number not in self._left:
            return None
        have, counted_in = self._left[number]
        if (value := units.convert(have, counted_in, unit)) is None:
            raise ValueError(f"counted in {counted_in or 'pieces'} but used in {unit or 'pieces'}")
        return value

    def take(self, number: str, unit: str, most: Fraction) -> Fraction:
        """Hand out up to `most`; returns how much there was."""
        try:
            got = min(self.left(number, unit) or _ZERO, most)
        except ValueError:
            return _ZERO
        if got:
            have, counted_in = self._left[number]
            self._left[number] = have - units.convert(got, unit, counted_in), counted_in
        return got


def kind_of(rec: Records, number: str) -> str:
    """How we come by a part: assembly (put together from its BOM), buy, make, software,
    or no_bom. A circuit board is bought assembled, unless other hardware goes onto it."""
    cls, part = rules.class_of(number), rec.by_number.get(number, {})
    if cls == "800":
        return "software"
    if cls != "400" and any(rules.class_of(line["child"]) != "800" for line in rec.lines_of(number)):
        return "assembly"
    if cls in ("100", "200"):
        return "no_bom"
    if cls in ("300", "500") or part.get("make_buy") == "Buy":
        return "buy"
    if not rec.lines_of(number) and any(s["pack_price"] for s in rec.sources_of(number)):
        return "buy"  # ours by design, but someone else makes it
    return "make"


def shopping(rec: Records, demands: list[Demand], stock: Stock | None = None) -> Shopping:
    """Everything these builds need. `stock` is drawn down, so pass the same one along
    to later lists."""
    stock = stock or Stock(rec)
    names = {d.name: d for d in demands}
    each = {d.name: _needs(rec, [Demand(d.name, d.product, 1)])[0] for d in demands}
    needs, from_stock = _needs(rec, demands, stock)
    notes = [f"{show(n)} × {number} {_name(rec, number)} from stock, so its parts aren't counted"
             for number, n in from_stock.items() if kind_of(rec, number) == "assembly"]
    items: list[Item] = []
    missing: list[str] = []

    for number, need in needs.items():
        kind = kind_of(rec, number)
        if kind == "no_bom" and need.by_build:
            missing.append(f"{number} {_name(rec, number)}: no BOM recorded, so its parts aren't counted")
        if kind not in ("buy", "make"):
            continue
        item = Item(kind, number, _name(rec, number), need.unit, missing=list(need.problems),
                    per_unit={d: e[number].total for d, e in each.items() if number in e})
        if kind == "make" and rec.by_number[number]["make_buy"] == "Modify" and not rec.lines_of(number):
            item.missing.append("doesn't say which part it's made from")
        used = from_stock.get(number, _ZERO)  # a modified part, already drawn in _needs
        padded = sum((names[b].spares.add_to(number, n, names[b].qty) for b, n in need.by_build.items()), _ZERO)
        if need.total:
            item.needed, item.with_spares = need.total, units.up(padded, need.unit)
        try:
            item.on_hand = stock.left(number, need.unit)
            if item.on_hand is not None:
                item.on_hand += used
        except ValueError as exc:
            item.missing.append(str(exc))
        if item.with_spares is not None:
            item.to_get = max(_ZERO, item.with_spares - (item.on_hand or _ZERO))
            stock.take(number, need.unit, item.with_spares - used)
        if kind == "buy":
            _price(rec, item)
        items.append(item)
        items += _board_components(rec, item, stock)

    costs = {d.name: sum((i.per_unit.get(d.name, _ZERO) * (i.unit_cost or _ZERO) for i in items), _ZERO) for d in demands}
    order = {"buy": 0, "component": 1, "make": 2}
    items.sort(key=lambda i: (order[i.kind], i.supplier.lower() or "~", i.part_number))
    missing += [f"{i.part_number} {i.description}: {'; '.join(i.missing)}" for i in items if i.missing]
    return Shopping(demands, items, costs, missing, notes)


def plans(rec: Records) -> tuple[list[tuple[Group, Shopping]], Stock]:
    """The shopping list of every planned run and build, and the stock none of them needs."""
    stock = Stock(rec)
    return [(g, shopping(rec, g.demands, stock)) for g in groups(rec)], stock


def _to_get(s: Shopping) -> dict[tuple[str, str, str], str]:
    return {(i.kind, i.part_number, i.description): show(i.to_get, i.unit) for i in s.items if i.to_get}


def moved(before: Records, after: Records) -> list[str]:
    """What a change does to the shopping lists, for the person approving it."""
    old = {g.name: s for g, s in plans(before)[0]}
    out = []
    for g, new in plans(after)[0]:
        was = old.get(g.name)
        if was is None:
            out.append(f"Shopping list for {g.name}: {new.summary}.")
            continue
        then, now = _to_get(was), _to_get(new)
        changed = [f"{k[1]} {then.get(k, 'none')} → {now.get(k, 'none')}"
                   for k in dict.fromkeys([*now, *then]) if then.get(k) != now.get(k)]
        if not changed and (was.to_spend, was.missing) == (new.to_spend, new.missing):
            continue
        text = f"Shopping list for {g.name}: " + (
            f"still {new.total}" if was.to_spend == new.to_spend else f"{money(was.to_spend)} → {new.total}")
        if changed:
            text += f". To get: {', '.join(changed[:6])}" + (f" and {len(changed) - 6} more" if len(changed) > 6 else "")
        out.append(text + ".")
    return out


# ── Working it out ──────────────────────────────────────────────────


@dataclass
class _Need:
    unit: str = ""
    by_build: dict[str, Fraction] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    @property
    def total(self) -> Fraction:
        return sum(self.by_build.values(), _ZERO)

    def problem(self, text: str) -> None:
        if text not in self.problems:
            self.problems.append(text)


def _name(rec: Records, number: str) -> str:
    return rec.by_number.get(number, {}).get("description", "")


def _parents_first(rec: Records, tops: list[str]) -> list[str]:
    done: list[str] = []
    seen: set[str] = set()

    def visit(n: str) -> None:
        if n not in seen:
            seen.add(n)
            for line in rec.lines_of(n):
                visit(line["child"])
            done.append(n)

    for n in tops:
        visit(n)
    return done[::-1]


def _needs(
    rec: Records, demands: list[Demand], stock: Stock | None = None,
) -> tuple[dict[str, _Need], dict[str, Fraction]]:
    """How much of every part, and how many of what has a BOM came from stock."""
    needs: dict[str, _Need] = {}
    from_stock: dict[str, Fraction] = {}
    for n in _parents_first(rec, [d.product for d in demands]):
        need = needs.get(n, _Need())
        lines = rec.lines_of(n)
        count = dict(need.by_build)
        if stock and lines and kind_of(rec, n) != "buy":
            for build in count:
                got = stock.take(n, "", count[build])
                count[build] -= got
                if got:
                    from_stock[n] = from_stock.get(n, _ZERO) + got
        for d in demands:  # what's being built is built, whatever is on the shelf
            if d.product == n:
                count[d.name] = count.get(d.name, _ZERO) + d.qty
        count = {b: c for b, c in count.items() if c}
        for line in lines if count else ():
            _add_line(needs.setdefault(line["child"], _Need()), line, count)
    return needs, from_stock


def _add_line(need: _Need, line: dict, count: dict[str, Fraction]) -> None:
    where = f"on {line['parent']}"
    if line["qty"].upper() == "AR":
        got = units.parse(line.get("estimate", ""))
        if got is None:
            return need.problem(f"as required {where}, with no estimate of how much")
    elif (got := units.amount(line["qty"], line["unit"])) is None:
        return need.problem(f"no usable quantity {where}")
    if not need.by_build:
        need.unit = got[1]
    value = units.convert(*got, need.unit)
    if value is None:
        return need.problem(f"measured in {got[1] or 'pieces'} {where} and in {need.unit or 'pieces'} elsewhere")
    for build, c in count.items():
        need.by_build[build] = need.by_build.get(build, _ZERO) + c * value
    return None


def _supplier(rec: Records, number: str) -> tuple[dict | None, str]:
    """Which supplier to use, and anything to say about the choice."""
    sources = rec.sources_of(number)
    if chosen := next((s for s in sources if s["preferred"].lower() in ("yes", "y", "true")), None):
        return chosen, ""
    if len(sources) < 2:
        return (sources[0] if sources else None), ""
    priced = [(got[0], i) for i, s in enumerate(sources) if (got := units.parse(s["unit_price"]))]
    pick = sources[min(priced)[1] if priced else 0]
    return pick, f"cheapest of {len(sources)} suppliers; none is marked preferred" if priced else ""


def _price(rec: Records, item: Item) -> None:
    source, remark = _supplier(rec, item.part_number)
    if source is None:
        item.missing.append("no supplier or price")
        return
    item.supplier, item.order_number, item.link = (source[k] for k in ("supplier", "supplier_order_number", "link"))
    if remark:
        item.notes.append(remark)
    if source["lead_time"]:
        item.notes.append(f"lead time {source['lead_time']}")
    price, pack = units.parse(source["pack_price"]), units.amount(source["pack_qty"] or "1", source.get("pack_unit", ""))
    if price is None or pack is None or not pack[0]:
        item.missing.append(f"no price from {item.supplier}")
        return
    item.pack, item.pack_price = show(*pack), price[0]
    size = units.convert(*pack, item.unit)
    if size is None and item.needed is None:
        return  # already listed, and there's no knowing which unit it will be
    if size is None:
        item.missing.append(f"used by the {item.unit}, so say how much is in a pack from {item.supplier}" if item.unit
                            else f"used in pieces but sold by the {pack[1]}")
        return
    item.unit_cost = price[0] / size
    if item.to_get is None:
        return
    order = item.to_get
    least = units.parse(source["minimum_order"])
    if order and least and not least[1] and least[0] * size / pack[0] > order:
        order = least[0] * size / pack[0]
    item.packs = -(-order // size)
    item.cost = item.packs * price[0]


def _board_components(rec: Records, board: Item, stock: Stock) -> list[Item]:
    """What has been bought ahead for a board, which its assembled price leaves out."""
    if rules.class_of(board.part_number) != "300":
        return []
    out = []
    for name in dict.fromkeys(c["component"] for c in rec.components if c["board"] == board.part_number):
        latest = [c for c in rec.components if (c["board"], c["component"]) == (board.part_number, name)][-1]
        item = Item("component", board.part_number, " ".join(x for x in (name, latest["description"]) if x),
                    supplier=latest["supplier"], order_number=latest["supplier_order_number"])
        left = item.on_hand = stock.components[board.part_number, name]
        per_board, paid = units.parse(latest["per_board"]), units.parse(latest["unit_cost"])
        if per_board is None:
            item.missing.append("doesn't say how many go on a board")
        elif board.to_get is not None:
            # Boards may only come in packs, so that's what the parts have to cover.
            boards = board.packs * (units.parse(board.pack) or (1, ""))[0] if board.packs else board.to_get
            item.per_unit = {b: n * per_board[0] for b, n in board.per_unit.items()}
            item.needed = item.with_spares = boards * per_board[0]
            item.to_get = max(_ZERO, item.needed - left)
            stock.components[board.part_number, name] = max(_ZERO, left - item.needed)
        if paid is None:
            item.missing.append("no price paid recorded")
        else:
            item.unit_cost = paid[0]
            item.cost = item.to_get * paid[0] if item.to_get is not None else None
        out.append(item)
    return out

