"""Planning a change to the engineering records: what each step may and may not do."""
import copy
from datetime import date

import pytest
from test_records import HANDLE_DRAWING, HANDLE_LIST, draw, line, part, tree  # noqa: F401

from orrery_lib.records import store
from orrery_lib.records.changes import ChangeRefused, RecordChange, plan, plan_approved, risk_of
from orrery_lib.records.exports import workbook
from orrery_lib.records.review import overview, product

TODAY = date(2026, 12, 25)
HANDLE, HOUSING, SCREW = "200-00001", "400-00001", "500-00001"


@pytest.fixture
def rec(tree):  # noqa: F811
    return tree[0]


@pytest.fixture
def put(tree):  # noqa: F811
    return tree[1]


def step(op, **args):
    return {"op": op, **args}


def nut(**more):
    return step("issue_part_number", **{"part_class": "500", "description": "Nut, hex, M3", "make_buy": "Buy",
                                        "manufacturer": "Acme", "manufacturer_pn": "N3"} | more)


def bom(child=SCREW, parent=HANDLE, op="set_bom_line", **more):
    return step(op, parent=parent, child=child, **more)


def refused(rec, *steps):
    with pytest.raises(ChangeRefused) as e:
        plan(rec, list(steps), TODAY)
    return str(e.value)


def fresh(rec):
    """The records as another reader would load them."""
    return store.Records(root=rec.root, **{k: copy.deepcopy(getattr(rec, k)) for k in store.REGISTERS})


def row(records, number):
    return records.by_number[number]


def files(p):
    return [(f.action, f.path.rsplit("/", 1)[-1], f.to.removeprefix(f.path.rsplit("/", 1)[0] + "/"))
            for f in p.preview.files]


# ── Parts ───────────────────────────────────────────────────────────


def test_a_new_part_gets_the_next_number_and_a_folder(rec):
    p = plan(rec, [nut()], TODAY)
    assert p.preview.issued == ["500-00002"] and p.changed == ["parts"]
    assert p.preview.files[0].path == "engineering/01_parts/500_purchased/500-00002_nut-hex-m3"
    new = row(p.after, "500-00002")
    assert (new["rev"], new["status"], new["folder"]) == ("", "Prototype", "01_parts/500_purchased/500-00002_nut-hex-m3/")
    made = plan(rec, [nut(part_class="400", make_buy="Make", description="Cap", material_spec="ASA", printed=True,
                          manufacturer="", manufacturer_pn="")], TODAY)
    assert (row(made.after, "400-00002")["rev"], row(made.after, "400-00002")["print_iteration"]) == ("X0", "X0.1")


def test_planning_changes_nothing_it_was_given(rec):
    before = fresh(rec)
    plan(rec, [nut(), bom("500-00002", qty="2"), step("bump_rev", part_number=HOUSING, what_changed="Rib")], TODAY)
    assert all(getattr(rec, k) == getattr(before, k) for k in store.REGISTERS)


def test_new_parts_that_are_refused(rec):
    assert "already have that part: 500-00001" in refused(rec, nut(manufacturer="ACME", manufacturer_pn="a-1"))
    assert "class 500 part is Buy" in refused(rec, nut(make_buy="Make"))
    assert "class 400 part is Make or Modify" in refused(rec, nut(part_class="400"))
    assert "no class 600" in refused(rec, nut(part_class="600"))
    assert "needs a description" in refused(rec, nut(description=" "))
    assert "same purchased part" not in refused(rec, nut(), nut(description="Other nut"))  # caught by the first check


def test_a_folder_that_was_never_registered(rec, put):
    put("01_parts/500_purchased/500-00002_nut/500-00002_datasheet.pdf")
    assert plan(rec, [nut()], TODAY).preview.issued == ["500-00003"]
    p = plan(fresh(rec), [nut(existing_folder="500-00002")], TODAY)
    assert p.preview.issued == ["500-00002"] and not p.preview.files
    assert row(p.after, "500-00002")["folder"] == "01_parts/500_purchased/500-00002_nut/"
    assert "isn't a part folder waiting" in refused(rec, nut(existing_folder=SCREW))


def test_material_and_maker_are_part_of_the_design(rec):
    assert "Bump its rev" in refused(rec, step("update_part", part_number=HOUSING, material_spec="ASA"))
    fixed = plan(rec, [step("update_part", part_number=HOUSING, material_spec="ASA", correction=True)], TODAY)
    assert row(fixed.after, HOUSING)["rev"] == "X1"
    both = plan(rec, [step("bump_rev", part_number=HOUSING, what_changed="PETG to ASA"),
                      step("update_part", part_number=HOUSING, material_spec="ASA")], TODAY)
    assert (row(both.after, HOUSING)["rev"], row(both.after, HOUSING)["print_iteration"]) == ("X2", "X2.1")
    assert "needs its own number" in refused(rec, step("update_part", part_number=SCREW, manufacturer="Other"))
    row(rec, HOUSING)["material_spec"] = ""  # filling a blank is never a design change
    assert plan(rec, [step("update_part", part_number=HOUSING, material_spec="ASA")], TODAY)


# ── Revs ────────────────────────────────────────────────────────────


def test_a_bump_records_history_and_archives_only_what_is_replaced(rec, put):
    folder = "01_parts/400_custom_parts/400-00001_housing"
    put(f"{folder}/400-00001_X2_housing.3dm")
    p = plan(rec, [step("bump_rev", part_number=HOUSING, what_changed="Thicker tab", why="Snapped")], TODAY)
    assert files(p) == [("archive", "400-00001_X1_housing.3dm", "archive/400-00001_X1_housing.3dm")]
    assert "still to come at rev X2: a new version of 400-00001_X1.2_housing.3mf, 400-00001_X1_housing.stp" \
        in p.preview.notices[0]
    h = p.after.history[-1]
    assert (h["date"], h["from_rev"], h["to_rev"], h["why"]) == ("2026-12-25", "X1", "X2", "Snapped")
    assert row(p.after, HANDLE)["rev"] == "X0"  # its own BOM didn't change


def test_an_archived_name_is_never_overwritten(rec, put):
    folder = "01_parts/400_custom_parts/400-00001_housing"
    put(f"{folder}/400-00001_X2_housing.3dm"), put(f"{folder}/archive/400-00001_X1_housing.3dm")
    p = plan(rec, [step("bump_rev", part_number=HOUSING, what_changed="Tab")], TODAY)
    assert files(p)[0][2] == "archive/400-00001_X1_housing-1.3dm"


def test_print_iterations(rec, put):
    folder = "01_parts/400_custom_parts/400-00001_housing"
    put(f"{folder}/400-00001_X1.3_housing.3mf")
    p = plan(rec, [step("bump_rev", part_number=HOUSING, kind="print", what_changed="4 walls")], TODAY)
    assert (row(p.after, HOUSING)["rev"], row(p.after, HOUSING)["print_iteration"]) == ("X1", "X1.3")
    assert files(p) == [("archive", "400-00001_X1.2_housing.3mf", "archive/400-00001_X1.2_housing.3mf")]
    assert "no print iteration" in refused(rec, step("bump_rev", part_number=HANDLE, kind="print", what_changed="x"))


def test_bumps_that_are_refused(rec):
    bump = lambda n=HOUSING, **k: step("bump_rev", part_number=n, **({"what_changed": "x"} | k))  # noqa: E731
    assert "has no rev" in refused(rec, bump(SCREW))
    assert "isn't newer" in refused(rec, bump(to_rev="X1"))
    assert "isn't a rev for a Prototype part" in refused(rec, bump(to_rev="B"))
    assert "say what changed" in refused(rec, bump(what_changed=""))
    assert "already gets a new rev" in refused(rec, bump(), bump())
    assert "isn't in the parts master" in refused(rec, bump("400-00099"))
    assert row(plan(rec, [bump(to_rev="X4")], TODAY).after, HOUSING)["rev"] == "X4"


def test_first_rev_of_a_part_without_one(rec):
    row(rec, HANDLE)["rev"] = ""
    p = plan(rec, [step("bump_rev", part_number=HANDLE, what_changed="")], TODAY)
    assert row(p.after, HANDLE)["rev"] == "X0" and p.changed == ["parts"]


def test_status(rec):
    p = plan(rec, [step("set_status", part_number=HANDLE, status="released")], TODAY)
    assert (row(p.after, HANDLE)["rev"], row(p.after, HANDLE)["status"]) == ("A", "Released")
    assert "2 of its parts aren't" in " ".join(p.preview.notices)
    assert p.preview.summary == "200-00001 is now Released at rev A"
    row(rec, HANDLE)["status"] = "Released"
    assert "Bump its rev" in refused(rec, step("set_status", part_number=HANDLE, status="Prototype"))
    assert "which is Obsolete" in refused(rec, step("set_status", part_number=SCREW, status="Obsolete"))
    assert risk_of([step("set_status", part_number=SCREW, status="Obsolete")]) == "high"
    assert risk_of([nut()]) == "medium"


def test_history_can_be_filled_in_and_moved(rec):
    rec.history.clear()
    p = plan(rec, [step("set_history", part_number=HOUSING, to_rev="X1", what_changed="Tab", on="2026-11-02")], TODAY)
    assert p.after.history[0]["date"] == "2026-11-02" and row(p.after, HOUSING)["rev"] == "X1"
    assert "use bump_rev" in refused(rec, step("set_history", part_number=HOUSING, to_rev="X2", what_changed="x"))
    moved = plan(p.after, [step("set_history", part_number=HOUSING, to_rev="X1", belongs_to=HANDLE)], TODAY)
    assert moved.after.history[0]["part_number"] == HANDLE


# ── BOMs ────────────────────────────────────────────────────────────


def test_one_bump_however_many_lines_change(rec):
    p = plan(rec, [nut(), bom("500-00002", qty="4", why="Tab too weak"), bom(qty="6")], TODAY)
    assert row(p.after, HANDLE)["rev"] == "X1"
    history = [h for h in p.after.history if h["part_number"] == HANDLE]
    assert len(history) == 1 and history[0]["why"] == "Tab too weak"
    assert history[0]["what_changed"] == "Added 500-00002 Nut, hex, M3 (qty 4); 500-00001 quantity 4 → 6"
    assert [(b["item"], b["child"]) for b in p.after.lines_of(HANDLE)] == [("1", HOUSING), ("2", SCREW), ("3", "500-00002")]
    assert "still to come at rev X1: a new version of 200-00001_X0_handle.pptx" in " ".join(p.preview.notices)


def test_replacing_a_line_keeps_its_place(rec):
    p = plan(rec, [nut(), bom("500-00002", replaces=SCREW)], TODAY)
    assert [(b["item"], b["child"], b["qty"]) for b in p.after.lines_of(HANDLE)] == [("1", HOUSING, "1"), ("2", "500-00002", "4")]
    assert p.after.history[-1]["what_changed"] == "500-00001 replaced by 500-00002 Nut, hex, M3 (qty 4)"
    changed = next(r for r in p.preview.rows if r.register_name == "BOM")
    assert [(f.name, f.before, f.after) for f in changed.fields] == [("child", SCREW, "500-00002")]


def test_a_removed_row_is_not_mistaken_for_an_added_one(rec):
    p = plan(rec, [nut(), bom(op="remove_bom_line"), bom("500-00002", qty="4")], TODAY)
    assert sorted(r.change for r in p.preview.rows if r.register_name == "BOM") == ["added", "removed"]


def test_corrections_and_first_boms_bump_nothing(rec):
    p = plan(rec, [bom(qty="6", correction=True)], TODAY)
    assert row(p.after, HANDLE)["rev"] == "X0" and p.changed == ["bom"]
    assert "corrects the record" in " ".join(p.preview.notices)
    row(rec, HANDLE)["status"] = "Released"
    assert "is Released" in refused(rec, bom(qty="6", correction=True))
    row(rec, HANDLE)["status"] = "Prototype"
    lines = rec.bom[:]
    rec.bom.clear()
    p = plan(rec, [bom(qty="4"), bom(HOUSING, qty="1")], TODAY)
    assert row(p.after, HANDLE)["rev"] == "X0" and len(p.after.bom) == len(lines)


def test_a_correction_and_a_design_change_in_one_go(rec):
    """One new rev, whose history tells the design change only."""
    p = plan(rec, [bom(HOUSING, op="remove_bom_line", correction=True, why="The drawing was wrong"),
                   bom(qty="6", why="It leaked")], TODAY)
    assert row(p.after, HANDLE)["rev"] == "X1"
    last = p.after.history[-1]
    assert (last["what_changed"], last["why"]) == ("500-00001 quantity 4 → 6", "It leaked")
    assert p.preview.summary == ("200-00001 X0 → X1: 500-00001 quantity 4 → 6; BOM of 200-00001 corrected: "
                                 f"removed {HOUSING} {row(rec, HOUSING)['description']}")


def test_the_summary_never_hides_a_new_rev(rec):
    rec.parts += [part("500-00002", "Washer", ""), part("500-00003", "Clip", "")]
    fill = [step("update_part", part_number=n, notes="seen") for n in (HOUSING, "500-00002", "500-00003")]
    p = plan(rec, [*fill, nut(), bom("500-00004", qty="4")], TODAY)
    assert p.preview.summary.startswith("New part 500-00004 Nut, hex, M3; 200-00001 X0 → X1: added 500-00004")
    assert p.preview.summary.endswith("400-00001: notes; and 2 more")


def test_an_explicit_bump_covers_its_bom_changes(rec):
    p = plan(rec, [step("bump_rev", part_number=HANDLE, what_changed="New seal"), bom(qty="6")], TODAY)
    assert row(p.after, HANDLE)["rev"] == "X1"
    assert [h["what_changed"] for h in p.after.history if h["part_number"] == HANDLE] == ["New seal"]


def test_bom_lines_that_are_refused(rec):
    rec.parts += [part("900-00001", "Jig"), part("500-00002", "Old nut", "", "Buy", "Obsolete"),
                  part("200-00002", "Outer")]
    rec.bom.append(line("200-00002", "1", HANDLE))
    assert "fixture" in refused(rec, bom("900-00001", qty="1"))
    assert "is Obsolete" in refused(rec, bom("500-00002", qty="1"))
    assert "loops back" in refused(rec, bom("200-00002", qty="1"))
    assert "can't have a BOM" in refused(rec, bom(HANDLE, parent=SCREW, qty="1"))
    assert "isn't a quantity" in refused(rec, bom(qty="some"))
    assert "isn't a quantity" in refused(rec, bom(qty="0"))
    assert "how many" in refused(rec, nut(), bom("500-00003"))
    assert "item 1 would be on two lines" in refused(rec, bom(item="1"))
    assert "nothing to change" in refused(rec, bom(qty="4"))
    assert "isn't on the BOM" in refused(rec, bom("200-00002", op="remove_bom_line"))


def test_a_supplier_name_can_be_corrected(rec):
    name = rec.sources[0]["supplier"]
    p = plan(rec, [step("set_source", part_number=SCREW, supplier=name, corrected_name="Digi-Key")], TODAY)
    assert [x["supplier"] for x in p.after.sources_of(SCREW)] == ["Digi-Key"]
    assert "already has" in refused(rec, step("set_source", part_number=SCREW, supplier="Digkey", corrected_name=name))


def test_a_length_needs_its_unit(rec):
    rec.parts += [part("500-00002", "Wire, 24 AWG", ""), part("200-00002", "Outer")]
    rec.bom.append(line("200-00002", "1", "500-00002", "90", "mm"))
    assert "is measured in mm" in refused(rec, bom("500-00002", qty="90"))
    for given, want in (({"qty": "90", "unit": "mm"}, "mm"), ({"qty": "90 mm"}, "mm"), ({"qty": "2 pcs"}, ""),
                        ({"qty": "2", "unit": "ea"}, "")):
        assert plan(rec, [bom("500-00002", **given)], TODAY).after.lines_of(HANDLE)[-1]["unit"] == want


def test_units(rec):
    p = plan(rec, [bom(qty="300 mm")], TODAY)
    assert (p.after.bom[1]["qty"], p.after.bom[1]["unit"]) == ("300", "mm")
    p = plan(p.after, [bom(qty="350")], TODAY)
    assert (p.after.bom[1]["qty"], p.after.bom[1]["unit"]) == ("350", "mm")
    p = plan(p.after, [bom(qty="ar")], TODAY)
    assert (p.after.bom[1]["qty"], p.after.bom[1]["unit"]) == ("AR", "")


def test_settling_a_line_clears_what_the_drawing_said(rec):
    for b in rec.bom:
        b["notes"] = "Drawing says 'something else'"
    assert plan(rec, [bom(qty="4")], TODAY).after.bom[1]["notes"] == ""
    p = plan(rec, [step("mark_checked", part_numbers=[HANDLE])], TODAY)
    assert [b["notes"] for b in p.after.bom] == ["", ""] and row(p.after, HANDLE)["checked"] == "2026-12-25"
    assert row(p.after, HANDLE)["rev"] == "X0"


# ── Suppliers and documents ─────────────────────────────────────────


def test_suppliers(rec):
    p = plan(rec, [step("set_source", part_number=SCREW, supplier="Digi-Key", pack_price="$24.00", pack_qty="50",
                        preferred=True)], TODAY)
    old, new = p.after.sources
    assert (new["unit_price"], new["last_checked"], new["preferred"], old["preferred"]) == ("0.48", "2026-12-25", "Yes", "")
    p = plan(rec, [step("set_source", part_number=SCREW, supplier="bolts inc", pack_price="25.46")], TODAY)
    assert len(p.after.sources) == 1 and p.after.sources[0]["unit_price"] == "0.2546"
    assert "above zero" in refused(rec, step("set_source", part_number=SCREW, supplier="X", pack_price="free"))
    assert "web address" in refused(rec, step("set_source", part_number=SCREW, supplier="X", link="javascript:x"))


def test_documents(rec, put):
    put("03_docs/system/PRD-SYS-004_old.md")
    new = step("issue_document_number", doc_type="prd", scope="sys", title="Requirements",
               location="engineering/03_docs/system/prd.md")
    p = plan(rec, [new], TODAY)
    assert p.preview.issued == ["PRD-SYS-005"] and "nothing is at" in p.preview.notices[0]
    p = plan(p.after, [step("update_document", number="PRD-SYS-005", rev="0.2", what_changed="Added limits")], TODAY)
    assert p.after.documents[0]["rev"] == "0.2" and p.changed == ["documents", "document_history"]
    assert p.after.document_history[0]["from_rev"] == "0.1"
    assert "isn't newer" in refused(p.after, step("update_document", number="PRD-SYS-005", rev="0.1", what_changed="x"))
    assert "say what changed" in refused(p.after, step("update_document", number="PRD-SYS-005", rev="1.0"))
    assert "already registered" in refused(p.after, new)


# ── Folders ─────────────────────────────────────────────────────────


def test_tidying_a_folder(rec, put):
    folder = "01_parts/400_custom_parts/400-00001_housing"
    put(f"{folder}/housing-v2.stp")
    tidy = lambda **k: step("tidy_folder", part_number=HOUSING, **k)  # noqa: E731
    p = plan(rec, [tidy(renames=[{"file": "housing-v2.stp", "new_name": "400-00001_X2_housing.stp"}]),
                   step("bump_rev", part_number=HOUSING, what_changed="Tab")], TODAY)
    assert files(p) == [("rename", "housing-v2.stp", "400-00001_X2_housing.stp"),
                        ("archive", "400-00001_X1_housing.stp", "archive/400-00001_X1_housing.stp")]
    rename = lambda new: refused(rec, tidy(renames=[{"file": "housing-v2.stp", "new_name": new}]))  # noqa: E731
    assert "must start with 400-00001" in rename("400-00002_X0_a.stp")
    assert "must start with 400-00001" in rename("../400-00001_X0_a.stp")
    assert "file type" in rename("400-00001_X2_housing.exe")
    assert "needs the rev" in rename("400-00001_housing.stp")
    assert "already a file" in rename("400-00001_X1_housing.stp")
    assert "no current file" in refused(rec, tidy(archive=["../../500_purchased/500-00001_screw/x"]))


def test_a_missing_folder_is_made(rec):
    rec.parts.append(part("200-00002", "Outer"))
    p = plan(rec, [step("tidy_folder", part_number="200-00002")], TODAY)
    assert files(p)[0][:2] == ("create_folder", "200-00002_outer")


# ── Approval ────────────────────────────────────────────────────────


def prepared(rec, *steps):
    p = plan(rec, list(steps), TODAY)
    issued = iter(p.preview.issued)
    kept = [{**s, "issued": next(issued)} if s["op"].startswith("issue_") else s for s in steps]
    return RecordChange(steps=kept, prepared_on=TODAY, preview=p.preview)


def test_numbers_taken_meanwhile_move_on_with_everything_that_uses_them(rec):
    change = prepared(rec, nut(), nut(description="Washer", manufacturer_pn="W3", notes="Goes with 500-00002"),
                      bom("500-00002", qty="4"), bom("500-00003", qty="8"))
    rec.parts.append(part("500-00002", "Someone else's part", "", "Buy", material_spec="x"))
    p = plan_approved(fresh(rec), change, date(2026, 12, 28))
    assert p.preview.issued == ["500-00003", "500-00004"]
    assert row(p.after, "500-00004")["notes"] == "Goes with 500-00003"
    assert [(b["child"], b["qty"]) for b in p.after.lines_of(HANDLE)][2:] == [("500-00003", "4"), ("500-00004", "8")]
    assert p.after.history[-1]["date"] == "2026-12-28"


def test_an_approval_is_refused_when_the_records_moved_on(rec):
    change = prepared(rec, bom(qty="6"))
    assert plan_approved(fresh(rec), change, TODAY)
    rec.bom[1]["qty"] = "5"
    with pytest.raises(ChangeRefused, match="changed since"):
        plan_approved(fresh(rec), change, TODAY)
    rec.bom.pop()
    with pytest.raises(ChangeRefused, match="changed since"):
        plan_approved(fresh(rec), change, TODAY)


def test_an_approval_is_refused_when_its_files_moved(rec, put):
    change = prepared(rec, step("bump_rev", part_number=HOUSING, what_changed="Tab"))
    put("01_parts/400_custom_parts/400-00001_housing/400-00001_X2_housing.stp")
    with pytest.raises(ChangeRefused, match="no longer do"):
        plan_approved(fresh(rec), change, TODAY)


def test_steps_that_make_no_sense(rec):
    assert "no 'delete_part' step" in refused(rec, step("delete_part"))
    assert "bad 'bump_rev' step" in refused(rec, step("bump_rev", part_number=HOUSING, folder="/etc"))


# ── Going through the records, and the Excel copy ───────────────────


def test_review_works_inside_out_and_remembers_what_is_done(rec):
    rec.parts += [part("100-00001", "Kit"), part("700-00001", "Label")]
    rec.bom.append(line("100-00001", "1", HANDLE))
    o = overview(rec)
    assert [(p["part_number"], p["parts"], p["checked"]) for p in o["products"]] == [("100-00001", 4, 0)]
    assert o["not_on_any_bom"]["part_numbers"] == ["700-00001"]
    order = product(rec, "100-00001")["assemblies_in_order"]
    assert [a["part_number"] for a in order] == [HANDLE, "100-00001"]
    assert [ln["part_number"] for ln in order[0]["lines_to_check"]] == [HOUSING, SCREW]
    for n in (HOUSING, SCREW, HANDLE):
        rec.by_number[n]["checked"] = "2026-12-25"
    again = product(rec, "100-00001")["assemblies_in_order"][0]
    assert again["checked"] and not again["lines_to_check"] and not again["open_points"]


def test_the_excel_copy(rec):
    import io

    import openpyxl
    rec.by_number[SCREW]["notes"] = "=HYPERLINK(1)"
    wb = openpyxl.load_workbook(io.BytesIO(workbook(rec, TODAY)))
    assert wb.sheetnames == ["Parts", "Suppliers", "BOMs", "Rev history", "Documents", "Document history"]
    assert [c.value for c in wb["BOMs"][4]][:7] == [HANDLE, 1, 2, SCREW, "Screw, flat head", None, 4]
    notes = wb["Parts"].cell(5, store.REGISTERS["parts"][1].index("notes") + 1)
    assert (notes.value, notes.data_type) == ("=HYPERLINK(1)", "s")
