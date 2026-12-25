"""Planning builds: quantities through the BOM tree, stock, spares, cost, and the files."""
import csv
import io
from datetime import date
from fractions import Fraction

import openpyxl
import pytest
from test_record_changes import refused, step  # noqa: F401
from test_records import line, part, tree  # noqa: F401

from orrery_lib.records import build_files, store, units
from orrery_lib.records.audit import audit
from orrery_lib.records.changes import RecordChange, plan, plan_approved, with_numbers
from orrery_lib.records.purchasing import Demand, Spares, Stock, plans, shopping

TODAY = date(2026, 12, 25)
UNIT, HANDLE, HOUSING, SCREW, GLUE, WIRE, BOARD, FINAL, PIN, ROD = (
    "100-00001", "200-00001", "400-00001", "500-00001", "500-00002", "500-00003", "300-00001", "300-00002",
    "400-00002", "500-00004")


def source(number, supplier="Bolts Inc", price="10", pack="1", unit="", **more):
    row = {c: "" for c in store.REGISTERS["sources"][1]}
    each = f"{float(price) / float(pack):.4f}" if price else ""
    return row | {"part_number": number, "supplier": supplier, "pack_price": price, "pack_qty": pack,
                  "pack_unit": unit, "unit_price": each, **more}


@pytest.fixture
def rec(tree):  # noqa: F811
    """A finished unit: a handle (housing, 4 screws, glue as required) and a finished
    board (the bought board, 300 mm of wire, 2 pins cut from rod), plus 2 more screws."""
    rec, put = tree
    buy = lambda n, d: part(n, d, "", "Buy")  # noqa: E731
    rec.parts += [part(UNIT, "Unit"), buy(GLUE, "Glue"), buy(WIRE, "Wire"), part(BOARD, "PCBA, sensor", "X2"),
                  part(FINAL, "PCBA, final"), part(PIN, "Pin", make_buy="Modify"), buy(ROD, "Rod")]
    rec.bom += [line(HANDLE, "3", GLUE, "AR"), line(UNIT, "1", HANDLE), line(UNIT, "2", FINAL),
                line(UNIT, "3", SCREW, "2"), line(FINAL, "1", BOARD), line(FINAL, "2", WIRE, "300", "mm"),
                line(FINAL, "3", PIN, "2"), line(PIN, "", ROD, "1")]
    rec.sources[:] = [source(SCREW, price="12.73", pack="100", minimum_order="100"),
                      source(BOARD, "Board House", "14.50"), source(WIRE, "Wires", "44", "100", "ft"),
                      source(ROD, "Rods", "10", "20"), source(ROD, "Dear Rods", "30", "20"),
                      source(GLUE, "Glues", "46", "40", "mL")]
    put("01_parts/300_pcba/300-00001_sensor/300-00001_X2_bom-sensor.csv",
        "Comment,Designator,Manufacturer Part Number,JLCPCB Part #\nBuck converter,U2,TPS1,C191\n10uF,\"C1,C2\",CAP9,C77\n")
    return rec


def items(s, kind="buy"):
    return {i.part_number: i for i in s.of(kind)}


def want(rec, qty=10, spares="none", stock=None, product=UNIT):
    return shopping(rec, [Demand("X", product, qty, Spares.read(spares))], stock)


def count(rec, number, qty, unit=""):
    rec.on_hand.append({"part_number": number, "qty": str(qty), "unit": unit, "counted": "", "notes": ""})


def build(**more):
    return step("plan_build", **{"product": UNIT, "qty": "10", "spares": "10%"} | more)


def table(files, name):
    text = next(data for path, data in files if path.endswith(name)).decode()
    return list(csv.DictReader(io.StringIO(text)))


# ── Amounts ─────────────────────────────────────────────────────────


def test_amounts():
    assert units.parse("100 ft") == (100, "ft") and units.parse("40 pcs") == (40, "") == units.parse("40")
    assert units.parse("1,000") == (1000, "") and units.parse("2 ml") == (2, "mL") and units.parse("5 inches") == (5, "in")
    assert units.parse("some") is units.parse("3 bags") is units.parse("") is None
    assert units.convert(Fraction(100), "ft", "mm") == 30480 and units.convert(Fraction(1), "g", "mL") is None
    assert units.up(Fraction(10) * Fraction(11, 10), "") == 11  # not 12


def test_spares():
    assert str(Spares.read("10 %; 500-00004: 20 ; 300-00001:5%")) == "10%; 300-00001: 5%; 500-00004: 20"
    assert [str(Spares.read(t)) for t in ("0", "none", "2", "1 extra unit")] == ["none", "none", "2 units", "1 unit"]
    for bad in ("lots", "10%; screws: 5", "2.5 units"):
        with pytest.raises(ValueError):
            Spares.read(bad)


# ── What a build takes ──────────────────────────────────────────────


def test_quantities_multiply_through_every_level(rec):
    s = want(rec)
    buy, make = items(s), items(s, "make")
    assert (buy[SCREW].per_unit["X"], buy[SCREW].needed) == (6, 60)  # 4 on the handle, 2 on the unit
    assert (buy[WIRE].needed, buy[WIRE].unit) == (3000, "mm") and buy[BOARD].needed == 10
    assert (make[PIN].needed, buy[ROD].needed, make[HOUSING].needed) == (20, 20, 10)
    assert not {HANDLE, FINAL, UNIT} & (set(buy) | set(make))  # put together, not bought


def test_whole_packs_minimum_orders_and_cost(rec):
    s = want(rec)
    buy = items(s)
    assert (buy[SCREW].packs, buy[SCREW].cost) == (1, Fraction("12.73"))
    assert (buy[WIRE].packs, buy[WIRE].pack, buy[WIRE].cost) == (1, "100 ft", 44)  # 3 m of a 30 m spool
    assert buy[BOARD].cost == 145 and (buy[ROD].supplier, buy[ROD].cost) == ("Rods", 10)
    assert "none is marked preferred" in buy[ROD].notes[0]
    assert s.to_spend == Fraction("12.73") + 44 + 145 + 10
    # One unit: 6 screws, 300 mm of 30480, a board, 2 rods.
    assert s.unit_costs["X"] == 6 * Fraction("0.1273") + Fraction(44 * 300, 30480) + Fraction("14.5") + 1
    rec.sources[1]["minimum_order"] = "25"
    assert items(want(rec))[BOARD].packs == 25


def test_what_isnt_known_is_listed_not_guessed(rec):
    s = want(rec)
    assert items(s)[GLUE].to_get is None and items(s)[GLUE].cost is None
    assert s.missing == [f"{GLUE} Glue: as required on {HANDLE}, with no estimate of how much"]
    rec.bom[2]["estimate"] = "2 mL"
    s = want(rec, 30)
    assert (items(s)[GLUE].needed, items(s)[GLUE].packs) == (60, 2) and not s.missing
    rec.sources[2]["pack_unit"] = ""
    assert "how much is in a pack" in want(rec).missing[0]
    rec.sources[:] = [x for x in rec.sources if x["part_number"] != BOARD]
    s = want(rec)
    assert f"{BOARD} PCBA, sensor: no supplier or price" in s.missing and "still missing" in s.summary
    rec.bom[:] = [x for x in rec.bom if x["parent"] != HANDLE]
    assert any(m.startswith(f"{HANDLE} Handle subassembly: no BOM recorded") for m in want(rec).missing)


def test_spares_are_added_once_and_per_part(rec):
    buy = items(want(rec, 10, "10%"))
    assert (buy[SCREW].with_spares, buy[BOARD].with_spares, buy[ROD].with_spares) == (66, 11, 22)
    buy = items(want(rec, 10, f"2 units; {SCREW}: 20; {BOARD}: 0"))
    assert (buy[SCREW].with_spares, buy[BOARD].with_spares, buy[ROD].with_spares) == (80, 10, 24)


def test_stock_comes_off_including_finished_subassemblies(rec):
    count(rec, SCREW, 50)
    count(rec, HANDLE, 4)
    count(rec, WIRE, 5, "ft")
    s = want(rec)
    buy = items(s)
    assert (buy[SCREW].needed, buy[SCREW].on_hand, buy[SCREW].to_get) == (44, 50, 0)  # 6 handles × 4 + 20
    assert items(s, "make")[HOUSING].needed == 6 and buy[SCREW].cost == 0
    assert buy[WIRE].on_hand == 1524 and buy[WIRE].to_get == 1476
    assert s.notes == [f"4 × {HANDLE} Handle subassembly from stock, so its parts aren't counted"]
    count(rec, PIN, 5)
    s = want(rec, 10, "10%")
    assert (items(s, "make")[PIN].on_hand, items(s, "make")[PIN].to_get, items(s)[ROD].needed) == (5, 17, 15)


def test_finished_units_in_stock_dont_make_a_build_smaller(rec):
    count(rec, UNIT, 5)
    assert items(want(rec))[SCREW].needed == 60


def test_two_lists_never_count_the_same_stock(rec):
    count(rec, SCREW, 100)
    stock = Stock(rec)
    first, second = want(rec, 10, stock=stock), want(rec, 10, stock=stock)
    assert (items(first)[SCREW].to_get, items(second)[SCREW].on_hand, items(second)[SCREW].to_get) == (0, 40, 20)


# ── Boards ──────────────────────────────────────────────────────────


def ahead(**more):
    return step("buy_board_component", **{"board": BOARD, "component": "c77", "qty": "50", "paid": "$25"} | more)


def test_components_bought_ahead_add_to_a_boards_cost(rec):
    p = plan(rec, [ahead(supplier="Board House")], TODAY)
    row = p.after.components[0]
    assert (row["component"], row["per_board"], row["unit_cost"], row["qty_left"]) == ("CAP9", "2", "0.5", "50")
    assert p.preview.summary == f"Bought 50 × CAP9 for {BOARD}"
    plain, s = want(rec), want(p.after)
    assert s.unit_costs["X"] - plain.unit_costs["X"] == 1 and s.to_spend == plain.to_spend  # already paid
    s = want(p.after, 40)
    short = s.of("component")[0]
    assert (short.needed, short.on_hand, short.to_get, short.cost) == (80, 50, 30, 15)


def test_what_can_be_bought_ahead(rec):
    assert f"built up from {BOARD}" in refused(rec, ahead(board=FINAL))
    assert "isn't a circuit board" in refused(rec, ahead(board=HANDLE))
    assert "how many go on each board" in refused(rec, ahead(component="XYZ"))
    p = plan(rec, [ahead(component="XYZ", per_board="3", paid="")], TODAY)
    assert "Check the part number" in " ".join(p.preview.notices) and "no price" in " ".join(p.preview.notices)
    p = plan(rec, [ahead(), ahead(qty="10", paid="6")], TODAY)
    assert "already recorded" in refused(p.after, ahead())
    p = plan(p.after, [step("count_board_component", board=BOARD, component="CAP9", left="15")], TODAY)
    assert [c["qty_left"] for c in p.after.components] == ["5", "10"]  # the oldest go first
    assert "more CAP9 than" in refused(p.after, step("count_board_component", board=BOARD, component="CAP9", left="61"))


# ── Steps ───────────────────────────────────────────────────────────


def test_planning_builds_that_share_a_run(rec):
    p = plan(rec, [build(run="January sensors", month="2027-01", purpose="Pilot"),
                   build(product=HANDLE, qty="5", spares="none", run="january sensors", month="2027-01")], TODAY)
    one, two = p.after.builds
    assert (one["build_id"], one["run"], one["status"], one["spares"]) == ("B-0001", "2027-01_january-sensors", "Planned", "10%")
    assert two["run"] == one["run"] and one["folder"] == f"02_builds/B-0001_{UNIT}_2027-01"
    assert [f.path.rsplit("/", 1)[-1] for f in p.preview.files] == [
        f"B-0001_{UNIT}_2027-01", "2027-01_january-sensors", f"B-0002_{HANDLE}_2027-01"]
    assert p.preview.summary.startswith(f"New build B-0001: 10 × {UNIT} Unit; New build B-0002")
    assert any(n.startswith("Shopping list for 2027-01_january-sensors:") for n in p.preview.notices)
    (g, s), = plans(p.after)[0]
    assert items(s)[SCREW].needed == 80 and items(s)[SCREW].with_spares == 86  # 66 + 20


def test_builds_that_cant_be_planned(rec):
    assert "how many spares" in refused(rec, build(spares=""))
    assert "isn't an amount of spares" in refused(rec, build(spares="some"))
    assert "whole number" in refused(rec, build(qty="0"))
    assert "no BOM recorded" in refused(rec, build(product=HOUSING))
    assert "isn't in the parts master" in refused(rec, build(part_spares=[{"part_number": "500-00099", "spares": "5"}]))
    assert "looks like 2027-01" in refused(rec, build(month="January"))


def test_changing_and_cancelling_a_build(rec):
    rec = plan(rec, [build(part_spares=[{"part_number": SCREW, "spares": "5"}])], TODAY).after
    p = plan(rec, [step("change_build", build_id="b-0001", qty="30")], TODAY)
    assert "B-0001: quantity 10 → 30" in p.preview.summary
    note = next(n for n in p.preview.notices if n.startswith("Shopping list for B-0001"))
    assert f"{SCREW} 65 → 185" in note and "$" in note
    p = plan(rec, [step("change_build", build_id="B-0001", part_spares=[{"part_number": BOARD, "spares": "1"}])], TODAY)
    assert p.after.builds[0]["spares"] == f"10%; {BOARD}: 1; {SCREW}: 5"
    assert note.endswith("400-00002 22 → 66.") and "so far, with 1 thing still missing. To get:" in note
    p = plan(rec, [step("change_build", build_id="B-0001", cancel=True, why="No budget")], TODAY)
    assert p.after.builds[0]["status"] == "Cancelled" and not plans(p.after)[0]
    assert "is Cancelled" in refused(p.after, step("change_build", build_id="B-0001", qty="5"))
    assert "B-0002" in plan(p.after, [build()], TODAY).preview.issued  # never reused


def test_counting_stock(rec):
    counts = [{"part_number": SCREW, "qty": "40"}, {"part_number": WIRE, "qty": "30 ft"}]
    p = plan(rec, [step("set_on_hand", counts=counts)], TODAY)
    assert [(s["part_number"], s["qty"], s["unit"], s["counted"]) for s in p.after.on_hand] == [
        (SCREW, "40", "", "2026-12-25"), (WIRE, "30", "ft", "2026-12-25")]
    more = [{"part_number": SCREW, "qty": "100", "received": True}, {"part_number": WIRE, "qty": "12 in", "received": True}]
    p = plan(p.after, [step("set_on_hand", counts=more)], TODAY)
    assert [(s["qty"], s["unit"]) for s in p.after.on_hand] == [("140", ""), ("31", "ft")]
    assert "used by the mm" in refused(rec, step("set_on_hand", counts=[{"part_number": WIRE, "qty": "3"}]))
    assert "used in pieces" in refused(rec, step("set_on_hand", counts=[{"part_number": SCREW, "qty": "3 ft"}]))
    assert "isn't a count" in refused(rec, step("set_on_hand", counts=[{"part_number": SCREW, "qty": "a few"}]))


def test_estimates_and_pack_sizes_need_no_new_rev(rec):
    p = plan(rec, [step("set_estimate", parent=HANDLE, child=GLUE, estimate="1.5 ml"),
                   step("set_source", part_number=WIRE, supplier="Wires", pack_qty="50 ft")], TODAY)
    assert p.after.by_number[HANDLE]["rev"] == "X0" and p.after.lines_of(HANDLE)[2]["estimate"] == "1.5 mL"
    s = p.after.sources_of(WIRE)[0]
    assert (s["pack_qty"], s["pack_unit"], s["unit_price"]) == ("50", "ft", "0.88")
    assert "needs no estimate" in refused(rec, step("set_estimate", parent=HANDLE, child=SCREW, estimate="2"))
    p = plan(p.after, [step("set_bom_line", parent=HANDLE, child=GLUE, qty="2 mL", correction=True)], TODAY)
    assert p.after.lines_of(HANDLE)[2]["estimate"] == ""


def test_an_amended_change_keeps_its_numbers_straight(rec):
    """Two new parts and a line using the first, amended after another approval took a number."""
    def nut(i):
        return step("issue_part_number", part_class="500", description=f"Nut {i}", make_buy="Buy", manufacturer="M",
                    manufacturer_pn=f"N{i}")
    first = plan(rec, [nut(1), nut(2)], TODAY)
    steps = with_numbers([nut(1), nut(2)], first)
    assert [s["issued"] for s in steps] == ["500-00005", "500-00006"]
    steps.append(step("set_bom_line", parent=UNIT, child="500-00005", qty="1"))
    later = plan(rec, [nut(9)], TODAY).after  # someone else's part takes 500-00005
    p = plan(later, steps, TODAY)
    steps = with_numbers(steps, p)
    assert steps[2]["child"] == "500-00006" and [s.get("issued") for s in steps] == ["500-00006", "500-00007", None]
    again = plan(later, [*steps, step("set_bom_line", parent=UNIT, child="500-00007", qty="1")], TODAY)
    assert [b["child"] for b in again.after.lines_of(UNIT)][-2:] == ["500-00006", "500-00007"]
    assert again.after.by_number["500-00006"]["description"] == "Nut 1"


def test_an_approved_build_gets_the_next_free_id(rec):
    p = plan(rec, [build(run="pilot")], TODAY)
    change = RecordChange(steps=with_numbers([build(run="pilot")], p), prepared_on=TODAY, preview=p.preview)
    other = plan(rec, [build(product=HANDLE, run="pilot")], TODAY).after  # starts the run first
    p = plan_approved(other, change, TODAY)
    assert p.preview.issued == ["B-0002"] and len(p.preview.files) == 1


# ── Files ───────────────────────────────────────────────────────────


def written(rec):
    files = list(build_files.outdated(rec, TODAY))
    for path, data in files:
        (rec.root / path).parent.mkdir(parents=True, exist_ok=True)
        (rec.root / path).write_bytes(data)
    return files


def test_the_files_follow_the_records(rec):
    rec = plan(rec, [build(run="pilot"), build(product=HANDLE, run="pilot")], TODAY).after
    files = written(rec)
    assert sorted(p.removeprefix("engineering/02_builds/") for p, _ in files) == sorted([
        f"B-0001_{UNIT}_2026-12/README.md", f"B-0001_{UNIT}_2026-12/build-bom.csv", f"B-0002_{HANDLE}_2026-12/README.md",
        f"B-0002_{HANDLE}_2026-12/build-bom.csv", "runs/2026-12_pilot/README.md", "runs/2026-12_pilot/purchasing.csv",
        "runs/2026-12_pilot/shopping-list.xlsx"])
    bom = table(files, "build-bom.csv")
    assert [(r["level"], r["part_number"], r["qty_per_unit"], r["total_needed"]) for r in bom][:4] == [
        ("1", HANDLE, "1", "10"), ("2", HOUSING, "1", "10"), ("2", SCREW, "4", "40"), ("2", GLUE, "AR", "AR")]
    buying = {r["part_number"]: r for r in table(files, "purchasing.csv")}
    assert (buying[SCREW][f"per_unit_B-0001_{UNIT}"], buying[SCREW][f"per_unit_B-0002_{HANDLE}"], buying[SCREW]["to_get"]) == (
        "6", "4", "110")
    book = openpyxl.load_workbook(rec.root / "engineering/02_builds/runs/2026-12_pilot/shopping-list.xlsx")
    assert book.sheetnames == ["To buy", "To make", "Missing information", "Builds"]
    assert "Printing material isn't included" in book["To buy"]["A1"].value
    assert not written(rec)  # nothing changed, nothing rewritten
    rec = plan(rec, [step("set_bom_line", parent=HANDLE, child=SCREW, qty="5", why="Loose")], TODAY).after
    assert [p.rsplit("/", 1)[-1] for p, _ in written(rec)] == ["build-bom.csv", "build-bom.csv", "purchasing.csv", "shopping-list.xlsx"]
    rec = plan(rec, [step("bump_rev", part_number=HOUSING, what_changed="Thicker wall")], TODAY).after
    names = [p.rsplit("/", 1)[-1] for p, _ in written(rec)]
    assert names == ["build-bom.csv", "build-bom.csv", "shopping-list.xlsx"]  # it names the rev to print
    assert not list(build_files.outdated(rec, date(2027, 1, 5)))  # a new day alone changes nothing
    rec = plan(rec, [step("change_build", build_id="B-0002", cancel=True)], TODAY).after
    assert [p.rsplit("/", 1)[-1] for p, _ in written(rec)] == ["README.md", "purchasing.csv", "shopping-list.xlsx", "README.md"]


def test_an_old_shopping_list_cant_be_bought_from(rec):
    def reason(folder):
        book = openpyxl.load_workbook(rec.root / f"engineering/02_builds/{folder}/shopping-list.xlsx")
        return book["Nothing to buy"]["A3"].value if "Nothing to buy" in book.sheetnames else None

    alone, run = f"B-0001_{UNIT}_2026-12", "runs/2026-12_pilot"
    rec = plan(rec, [build(), build(product=HANDLE, run="pilot")], TODAY).after
    written(rec)
    assert reason(alone) is None is reason(run)
    rec = plan(rec, [step("change_build", build_id="B-0001", run="pilot")], TODAY).after
    files = written(rec)
    assert "Use that run's list" in reason(alone) and reason(run) is None
    assert table(files, f"{alone}/purchasing.csv") == [] and not written(rec)
    rec = plan(rec, [step("change_build", build_id="B-0001", leave_run=True),
                     step("change_build", build_id="B-0002", cancel=True)], TODAY).after
    written(rec)
    assert reason(alone) is None and "Nothing is planned" in reason(run)
    rec = plan(rec, [step("change_build", build_id="B-0001", cancel=True)], TODAY).after
    written(rec)
    assert reason(alone) == "B-0001 is cancelled." and not written(rec)


def test_made_files_and_registers_are_protected():
    ok, no = store.protected_reason, "engineering/02_builds"
    assert ok(f"{no}/B-0001_100-00001_2027-01/photo.jpg") is None is ok(f"{no}/B-0001_100-00001_2027-01/photos/README.md")
    for path in ("builds.csv", "on-hand.csv", "board-components.csv", "B-0001_100-00001_2027-01", "runs", "runs/2027-01_x",
                 "B-0001_100-00001_2027-01/build-bom.csv", "runs/2027-01_x/shopping-list.xlsx", ""):
        assert ok(f"{no}/{path}"), path


def test_the_audit_checks_builds(rec):
    rec = plan(rec, [build()], TODAY).after
    assert [f.message for f in audit(rec) if f.check == "U1"] == ["B-0001 has no folder"]
    written(rec)
    assert not [f for f in audit(rec) if f.check in ("U1", "P3")]
    rec.builds[0]["product"] = "100-00099"
    assert any(f.severity == "error" and "B-0001 builds 100-00099" in f.message for f in audit(rec))
