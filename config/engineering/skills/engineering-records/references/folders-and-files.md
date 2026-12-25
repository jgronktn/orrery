# Folders and files

## Tree

```
engineering/
  00_index/
    REG-SYS-001_parts-master.csv      the register of record
    REG-SYS-001_sources.csv
    REG-SYS-001_rev-history.csv
    REG-SYS-001_bom-lines.csv
    REG-SYS-002_document-register.csv
    REG-SYS-002_document-history.csv
    PROC-SYS-001_numbering-rules.md
    exports/                          generated workbooks for people; never edited
  01_parts/
    100_top_assemblies/<pn>_<short-name>/
    200_subassemblies/<pn>_<short-name>/
    300_pcba/<pn>_<short-name>/
    400_custom_parts/<pn>_<short-name>/
    500_purchased/<pn>_<short-name>/
    700_labels/<pn>_<short-name>/
    800_software/<pn>_<short-name>/
    900_fixtures/<pn>_<short-name>/
  02_builds/
    builds.csv
    on-hand.csv                      what's in stock, one count per part
    board-components.csv             components bought ahead for our boards
    LOG-SYS-001_print-log.csv        later
    LOG-SYS-002_lots.csv             later
    runs/<yyyy-mm>_<short-name>/     README and shopping list for builds bought for together
    <build-id>_<product-pn>_<yyyy-mm>/
  03_docs/
    system/  <product>/  templates/
```

Older engineering folders (`specs/`, `drafts/`, `templates/`, `design-docs/`, `certifications/`, `contractors/`, `testing/`, `archive/`, `attachments/`) sit beside these and stay as they are. Number or move a file from them only when asked.

Folders are flat by part number. The hierarchy lives only in bom-lines. Never nest part folders to mirror a BOM.

The CSV registers are the record. Workbooks in `exports/` are regenerated from them after every commit and carry a first-row notice that they are generated. If a person has edited an export, report the difference as a proposal against the CSV; do not copy it across silently.

## Names

- Part folder: `<part-number>_<short-lowercase-hyphenated-name>`. No rev, no supplier name. The number in the folder name must equal the number in the register. Some older folders carry a rev in their name; leave them until asked.
- File in a part folder: `<part-number>_<rev>_<name>.<ext>`; a print project uses the print iteration: `400-00001_X0.2_housing-bottom.3mf`.
- Software files carry the version in place of the rev: `800-00001_v1.4.2_firmware.bin`.
- Files for a purchased part have no rev: `500-00007_datasheet.pdf`, `_model.step`, `_drawing.pdf`, `_sds.pdf`, `_notes.md`.
- Each part folder holds only current files, plus `archive/` for superseded ones.

## What belongs in a part folder

| Class | Files |
|---|---|
| 100, 200 | BOM export (csv), drawing source and PDF |
| 300 | Pointer file to the board design repository and its rev, naming which variant of the project this part number is and which identity strap parts are fitted; fabrication outputs; BOM export and drawing for a hand-finished stage |
| 400 printed | Native CAD (`.3dm`), STEP (`.stp` or `.step`; design master), 3MF print project (manufacturing file). STL and G-code are not kept |
| 400 Modify | Modification drawing |
| 500 | Datasheet (saved copy, not a link), supplier model, safety data sheet for chemicals, notes |
| 700 | Artwork source and PDF |
| 800 | The current released binary exactly as flashed (the signed image if images are signed), its hash file, release notes, and an unversioned `<pn>_source.md` naming the repository, tag convention and release steps. Only released versions, never development builds. Older releases in `archive/` |
| 900 | One-piece or printed part: as a 400, plus usage notes. Fixture assembly: BOM export and drawing, as a 200. Fixture board: as a 300. Fixture software: as an 800 |

## Document numbers

`TYPE-SCOPE-NNN`, issued from the document register.

- Types: PRD, SRS, SPEC, API, EVTP, SOW, REG (registers), PROC (procedures), LOG (running logs), TMPL (templates).
- Scope: SYS for anything spanning products; a product code otherwise. The scope decides the folder under `03_docs/`.
- Documents that define one part (drawings, artwork, BOM exports) take that part's number, not a document number.
- Per-build files are identified by their build folder and take no number.
- Source file names carry no rev; the rev is in the document header and the register. Exported PDFs sent outside carry it: `PRD-SYS-001_r0.6.pdf`.
- Documents that live with code stay in their repository; the register records the location.

## Creating files and templates on request

Any file you create is named and placed by these rules, registered if it takes a number, and started from the matching file in `templates/` when one exists. A new template is a TMPL document under `03_docs/templates/` at rev 0.1. Prefer Markdown and CSV for anything you or another agent must read later; produce a workbook, slide file or PDF when a person asks for one.
