"""Engineering records: numbering, search, drawings and every audit check."""
import zipfile

import pytest

from orrery_lib.records import drawings, rules, store
from orrery_lib.records.audit import audit
from orrery_lib.records.boards import components
from orrery_lib.records.find import find, words

PART_COLS = store.REGISTERS["parts"][1]


HANDLE_DRAWING = "01_parts/200_subassemblies/200-00001_handle/200-00001_X0_handle.pptx"
HANDLE_LIST = (["1", "400-00001", "Handle housing", "1"], ["2", "500-00001", "Screw, flat head", "4"])


def part(number, description="Thing", rev="X0", make_buy="Make", status="Prototype", **more):
    row = {c: "" for c in PART_COLS}
    return row | {"part_number": number, "description": description, "rev": rev,
                  "make_buy": make_buy, "status": status, **more}


def line(parent, item, child, qty="1", unit=""):
    return {"parent": parent, "item": item, "child": child, "qty": qty, "unit": unit, "notes": ""}


def slide(rows, text="NOTE 1"):
    cell = "<a:tc><a:txBody><a:p><a:r><a:t>{}</a:t></a:r></a:p></a:txBody></a:tc>".format
    table = "".join("<a:tr>" + "".join(cell(c) for c in r) + "</a:tr>" for r in rows)
    return ('<p:sld xmlns:p="p" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            f"<a:tbl>{table}</a:tbl><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:sld>")


def draw(root, rel, *rows):
    """A drawing file with a parts list: (item, part number, description, qty) rows."""
    path = root / "engineering" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("ppt/slides/slide1.xml", slide([["ITEM", "PART NUMBER", "DESCRIPTION", "QTY"], *rows]))


@pytest.fixture
def tree(tmp_path):
    """A small consistent store: one assembly of a printed part and a bought screw."""
    def put(rel, text="x"):
        p = tmp_path / "engineering" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    draw(tmp_path, HANDLE_DRAWING, *HANDLE_LIST)
    for ext, rev in (("3dm", "X1"), ("stp", "X1"), ("3mf", "X1.2")):
        put(f"01_parts/400_custom_parts/400-00001_housing/400-00001_{rev}_housing.{ext}")
    put("01_parts/500_purchased/500-00001_screw/500-00001_datasheet.pdf")
    rec = store.Records(
        root=tmp_path,
        parts=[
            part("200-00001", "Handle subassembly", folder="01_parts/200_subassemblies/200-00001_handle/"),
            part("400-00001", "Handle housing", "X1", print_iteration="X1.2", material_spec="PETG",
                 folder="01_parts/400_custom_parts/400-00001_housing"),
            part("500-00001", "Screw, flat head", "", "Buy", manufacturer="Acme", manufacturer_pn="A1",
                 material_spec="M3 Phillips, 20 mm long",
                 folder="01_parts/500_purchased/500-00001_screw/"),
        ],
        sources=[{"part_number": "500-00001", "supplier": "Bolts Inc", "supplier_order_number": "9",
                  "link": "", "pack_price": "12.73", "pack_qty": "100", "unit_price": "0.1273",
                  "minimum_order": "", "lead_time": "", "preferred": "Yes", "last_checked": ""}],
        history=[{"date": "", "part_number": "400-00001", "from_rev": "X0", "to_rev": "X1",
                  "what_changed": "Thicker tab", "why": "Snapped", "first_build_used": ""}],
        bom=[line("200-00001", "1", "400-00001"), line("200-00001", "2", "500-00001", "4")],
        documents=[],
    )
    return rec, put


def checks(rec, only=None):
    return {(f.check, f.severity) for f in audit(rec, only)}


# ── Rules ───────────────────────────────────────────────────────────


def test_next_number_is_one_past_the_highest_not_a_count():
    assert rules.next_number("400", ["400-00001", "400-00014", "500-00020"]) == "400-00015"
    assert rules.next_number("800", []) == "800-00001"
    with pytest.raises(ValueError):
        rules.next_number("600", [])


@pytest.mark.parametrize("text,ok", [
    ("400-00001", True), ("400-1", False), ("600-00001", False), ("200-00000", False),
    ("100-000002", False), ("", False)])
def test_part_number_format(text, ok):
    assert rules.is_part_number(text) is ok


def test_revs_sort_prototype_then_release_then_versions():
    revs = ["B", "X10", "A", "X2", "X0"]
    assert sorted(revs, key=rules.rev_key) == ["X0", "X2", "X10", "A", "B"]
    assert rules.rev_key("v1.10.0") > rules.rev_key("v1.9.3")
    assert rules.rev_key("latest") is None


def test_what_may_go_on_a_bom():
    a, screw = part("200-00001"), part("500-00001")
    jig, firmware = part("900-00001"), part("800-00001")
    assert rules.bom_line_problem(a, screw) is None
    assert rules.bom_line_problem(jig, screw) is None
    assert "fixture" in rules.bom_line_problem(a, jig)
    assert "fixture BOM" in rules.bom_line_problem(jig, firmware)
    assert "can't have a BOM" in rules.bom_line_problem(screw, a)
    assert "can't have a BOM" in rules.bom_line_problem(part("400-00001"), screw)
    assert rules.bom_line_problem(part("400-00002", make_buy="Modify"), screw) is None


def test_cycles():
    assert rules.find_cycle([("a", "b"), ("b", "c"), ("a", "c")]) is None
    assert rules.find_cycle([("a", "b"), ("b", "c"), ("c", "a")]) == ["a", "b", "c", "a"]


# ── Files and registers ─────────────────────────────────────────────


@pytest.mark.parametrize("name,number,rev,it", [
    ("400-00001_X0.1_housing-btm.3mf", "400-00001", "X0", "X0.1"),
    ("400-00001_X0_housing-btm.3dm", "400-00001", "X0", None),
    ("400-00005-X0_button.3dm", "400-00005", "X0", None),
    ("100-000002_kit.3dm", "100-000002", None, None),
    ("400-00007_handle-pin.png", "400-00007", None, None),
    ("300-00001_A_bom-x.csv", "300-00001", "A", None),
    ("800-00001_v1.4.2_firmware.bin", "800-00001", "v1.4.2", None),
    ("K75p32.pdf", None, None, None)])
def test_file_names(name, number, rev, it):
    f = store.parse_file(f"x/{name}")
    assert (f.number, f.rev, f.print_iteration) == (number, rev, it)


def test_load_trims_and_reports_untidy_rows(tmp_path):
    with pytest.raises(store.NoRegisters):
        store.load(tmp_path)
    d = tmp_path / store.INDEX_DIR
    d.mkdir(parents=True)
    (d / "REG-SYS-001_parts-master.csv").write_text(
        ",".join(PART_COLS) + "\n200-00001,Handle ,X0,,Make,Prototype,,,,,\n,,,,,,,,,,\n")
    rec = store.load(tmp_path)
    assert rec.parts[0]["description"] == "Handle" and len(rec.parts) == 1
    assert rec.untidy == [("parts", 2), ("parts", 3)]


def test_tree_and_top_items(tree):
    rec, _ = tree
    rec.parts.append(part("100-00001", "Kit"))
    rec.bom.append(line("100-00001", "1", "200-00001"))
    assert [(r["level"], r["part_number"]) for r in rec.tree("100-00001")] == [
        (1, "200-00001"), (2, "400-00001"), (2, "500-00001")]
    assert rec.top_items("500-00001") == ["100-00001"]
    assert rec.top_items("100-00001") == []


# ── Search ──────────────────────────────────────────────────────────


def test_words_treat_spacing_and_units_alike():
    assert words("M2.5x17mm") == words("M2.5 x 17 mm")
    assert words("WA-SSTIE M 2.5x17mm") == words("WA-SSTIE M2.5 x 17 mm")
    assert words("Screws") == ["screw"]
    assert words("10 k\u03a9") == words("10 k\u2126") == words("10kohm")
    assert words("10 \u00b5F") == words("10 \u03bcF") == words("10uF")


def test_find_ranks_the_closest_first_and_keeps_near_misses(tree):
    rec, _ = tree
    rec.parts += [
        part("500-00002", "Screw, pan head", "", "Buy", material_spec="M3, 18 mm long"),
        part("500-00003", "Screw, flat head", "", "Buy", "Obsolete", material_spec="M3, 20 mm long")]
    hits = [h.part["part_number"] for h in find(rec, "flat head screw M3 20mm").parts]
    assert hits == ["500-00001", "500-00002"]
    assert "500-00003" in [h.part["part_number"]
                           for h in find(rec, "flat head screw", include_obsolete=True).parts]
    assert find(rec, "sheet metal bracket").parts == []
    assert find(rec, "500-00001").parts[0].part["part_number"] == "500-00001"
    assert [h.part["part_number"] for h in find(rec, part_class="400").parts] == ["400-00001"]


def test_sizes_must_match_exactly(tree):
    rec, _ = tree
    assert find(rec, "2mm").parts == [] and find(rec, "20mm").parts != []


def test_components_on_boards(tree):
    rec, put = tree
    folder = "01_parts/300_pcba/300-00001_main"
    put(f"{folder}/300-00001_X2_bom-main.csv",
        'Comment,Designator,Footprint,JLCPCB Part #\nTPS63900,"U3",WSON-10,C1\n10uF,"C1, C2",0603,C2\n')
    put(f"{folder}/300-00001_X2_pos-main.csv", "Designator,Mid X\nU3,1\n")
    put(f"{folder}/archive/300-00001_X1_bom-main.csv", "Comment,Designator\nOLD,U9\n")
    found = components(rec)
    assert [(c.value, c.qty, c.board_rev) for c in found] == [("TPS63900", "1", "X2"), ("10uF", "2", "X2")]
    assert find(rec, "TPS63900").on_boards[0].component.refs == "U3"


# ── Drawings ────────────────────────────────────────────────────────


def test_parts_list_from_a_drawing(tmp_path):
    path = tmp_path / "d.pptx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("ppt/slides/slide1.xml", slide(
            [["ITEM", "PART NUMBER", "DESCRIPTION", "QTY"], ["1", "400-00001", "Handle housing", "1"],
             ["2", "500-00003", "Epoxy", "AR"]]))
        z.writestr("ppt/slides/slide2.xml", slide([["Tool", "P/N", "Qty"], ["T1", "900-00001", "1"]]))
    d = drawings.read(path)
    assert d.text == ["NOTE 1", "NOTE 1"]
    bom, tools = drawings.parts_lists(d)
    assert [(r.item, r.part_number, r.qty) for r in bom] == [("1", "400-00001", "1"), ("2", "500-00003", "AR")]
    assert drawings.is_tools_list(tools) and not drawings.is_tools_list(bom)


# ── Audit: a clean store, then one fault at a time ──────────────────


def test_clean_store_has_nothing_to_report(tree):
    rec, _ = tree
    assert audit(rec) == []


def _set(rec, number, **fields):
    rec.by_number[number].update(fields)


FAULTS = {
    ("R1", "error"): lambda r, put: r.parts.append(dict(r.parts[0])),
    ("R2", "error"): lambda r, put: r.parts.append(part("400-00003", material_spec="PETG")),
    ("R3", "warning"): lambda r, put: _set(r, "200-00001", rev=""),
    ("R4", "warning"): lambda r, put: _set(r, "400-00001", material_spec="PETG/PLA"),
    ("R5", "warning"): lambda r, put: _set(r, "200-00001", notes="Fits 400-00099"),
    ("R6", "warning"): lambda r, put: r.history.clear(),
    ("R7", "warning"): lambda r, put: r.sources[0].update(unit_price="12.73"),
    ("R8", "info"): lambda r, put: r.untidy.append(("parts", 4)),
    ("B1", "error"): lambda r, put: _set(r, "500-00001", status="Obsolete"),
    ("B2", "error"): lambda r, put: r.bom.append(line("500-00001", "1", "200-00001")),
    ("B3", "warning"): lambda r, put: r.bom[1].update(item="3"),
    ("B4", "warning"): lambda r, put: r.bom[1].update(qty=""),
    ("B5", "warning"): lambda r, put: r.bom.clear(),
    ("B6", "error"): lambda r, put: (r.parts.append(part("900-00001", "Jig")),
                                     r.bom.append(line("200-00001", "3", "900-00001"))),
    ("B7", "info"): lambda r, put: r.parts.append(part("700-00001", "Label")),
    ("B9", "info"): lambda r, put: r.parts.append(part("300-00001", "PCBA, test fixture")),
    ("F1", "error"): lambda r, put: _set(r, "200-00001", folder="parts/200-00001_handle"),
    ("F2", "warning"): lambda r, put: put("01_parts/400_custom_parts/400-00001_housing/housing.stp"),
    ("F3", "warning"): lambda r, put: _set(r, "400-00001", rev="X0", print_iteration="X0.1"),
    ("F4", "warning"): lambda r, put: _set(r, "400-00001", print_iteration="X1.3"),
    ("F5", "warning"): lambda r, put: put("01_parts/500_purchased/500-00002_nut/500-00002_spec.pdf"),
    ("F7", "error"): lambda r, put: put("01_parts/500_purchased/500-00001_screw/500-00001_invoice.pdf"),
    ("C1", "warning"): lambda r, put: r.documents.append(
        {"number": "PRD-SYS-001", "title": "PRD", "location": "03_docs/system/PRD-SYS-001.md"}),
}


@pytest.mark.parametrize("expected", FAULTS, ids=lambda e: e[0])
def test_audit_finds(tree, expected):
    rec, put = tree
    FAULTS[expected](rec, put)
    rec.__dict__.pop("by_number", None), rec.__dict__.pop("folders", None)
    assert expected in checks(rec)


def test_one_supplier_needs_no_preference_but_two_do(tree):
    rec, _ = tree
    rec.sources[0]["preferred"] = ""
    assert audit(rec) == []
    rec.sources.append({**rec.sources[0], "supplier": "Digi-Key"})
    assert checks(rec) == {("R7", "warning")}
    rec.sources.clear()
    assert checks(rec) == {("R7", "warning")}


def test_audit_scope_and_history_about_another_part(tree):
    rec, _ = tree
    rec.history.append({**rec.history[0], "part_number": "500-00001", "what_changed": "Handle housing renumbered"})
    assert ("R5", "warning") in checks(rec, {"500-00001"})
    rec.history[-1]["what_changed"] = "Added 400-00001 Handle housing (qty 1)"
    assert ("R5", "warning") not in checks(rec)
    assert checks(rec, {"200-00001"}) == set()


def test_records_stay_out_of_the_search_index():
    assert store.is_record_file("engineering/00_index/REG-SYS-001_parts-master.csv")
    assert store.is_record_file("engineering/02_builds/builds.csv")
    assert not store.is_record_file("engineering/01_parts/500_purchased/500-00001_x/500-00001_datasheet.pdf")


# ── Drawings against the BOM ────────────────────────────────────────


def _redraw(rec, *rows, rel=HANDLE_DRAWING):
    draw(rec.root, rel, *rows)
    return drawings.compare(rec, "200-00001")


def test_a_drawing_is_compared_with_the_bom(tree):
    rec, _ = tree
    housing, screw = HANDLE_LIST
    assert drawings.compare(rec, "200-00001").differences == []
    assert _redraw(rec, housing, [*screw[:3], "5"]).differences == [
        "500-00001: quantity 5 on the drawing, 4 in the BOM"]
    assert _redraw(rec, housing).differences == ["500-00001 is in the BOM but not on the drawing"]
    assert _redraw(rec, housing, ["2", "500-00009", "Nut", "4"]).differences == [
        "item 2 is 500-00009 on the drawing, 500-00001 in the BOM"]
    assert _redraw(rec, housing, screw, ["3", "TBD", "Glue", "AR"]).unnumbered == ["'Glue' (item 3)"]
    renamed = _redraw(rec, housing, ["2", "500-00001", "Screw", "4.0"])
    assert not renamed.differences and len(renamed.renamed) == 1


def test_audit_reports_drawings(tree):
    rec, put = tree
    _redraw(rec, HANDLE_LIST[0])
    assert ("D3", "error") in checks(rec)
    _set(rec, "200-00001", rev="X1")  # the drawing is behind: expected to differ, so only that is said
    assert {c for c, _ in checks(rec)} == {"D2", "R6"}
    put(HANDLE_DRAWING, "not a drawing")
    _set(rec, "200-00001", rev="X0")
    assert checks(rec) == {("D3", "warning")}
    (rec.root / "engineering" / HANDLE_DRAWING).unlink()
    assert checks(rec) == {("D1", "warning"), ("F4", "info")}


def test_the_newest_copy_of_a_drawing_counts(tree):
    import os
    rec, _ = tree
    assert _redraw(rec, HANDLE_LIST[0], rel=HANDLE_DRAWING.replace("_handle.pptx", "_handle-1.pptx"))
    os.utime(rec.root / "engineering" / HANDLE_DRAWING, (1, 1))
    assert drawings.compare(rec, "200-00001").differences


# ── What nobody may change by hand ──────────────────────────────────


@pytest.mark.parametrize("path,held", [
    ("engineering/00_index/REG-SYS-001_parts-master.csv", True),
    ("engineering/00_index", True), ("engineering/01_parts", True), ("engineering", True),
    ("engineering/01_parts/300_pcba", True), ("engineering/00_index/exports/x.xlsx", True),
    ("engineering/02_builds/B1/release-package/a.pdf", True),
    ("engineering/00_index/old-workbook.xlsx", False),
    ("engineering/01_parts/300_pcba/300-00001_main", False),
    ("engineering/01_parts/300_pcba/300-00001_main/a.pdf", False),
    ("engineering/specs", False), ("corporate/00_index", False)])
def test_protected_paths(path, held):
    assert bool(store.protected_reason(path)) is held


def test_older_registers_without_the_checked_column_still_load(tmp_path):
    d = tmp_path / store.INDEX_DIR
    d.mkdir(parents=True)
    old = [c for c in PART_COLS if c != "checked"]
    (d / "REG-SYS-001_parts-master.csv").write_text(",".join(old) + "\n200-00001,Handle,X0,,Make,Prototype,,,,,\n")
    assert store.load(tmp_path).parts[0]["checked"] == ""


def test_next_revs():
    assert [rules.next_rev(r) for r in ("", "X0", "X9", "A")] == ["X0", "X1", "X10", "B"]
    with pytest.raises(ValueError):
        rules.next_rev("Z")
    assert rules.design_rev("X1.2") == "X1" and rules.design_rev("v1.4.2") == "v1.4.2"
    assert rules.split_qty("300 mm") == ("300", "mm") and rules.split_qty("2 ea") == ("2", "")
