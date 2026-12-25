# Tool interface

These are the tools the harness provides. Names and fields are the contract; implementation is the harness's.

Paths are relative to the document store, so they start with `engineering/`. Record tools never touch anything outside it.

**What works today:** everything under "Reading". The tools under "Changing records" are not available yet. If asked for a change, work out exactly what it would be (rows, files, revs), say that you can't make it yet, and don't claim it was done.

## Reading (no approval)

| Tool | Input | Returns |
|---|---|---|
| `find_parts` | query, part_class?, status?, include_obsolete? | parts matching a description, spec, number or keyword; components already on our boards; our datasheets that mention it |
| `get_part` | part_number | parts master row, sources, rev history, files in its folder |
| `get_bom` | part_number, indented? | direct children, or the full tree |
| `where_used` | part_number | every parent, up to top-level items |
| `next_free` | part_class | the number the next issue would get (advisory) |
| `read_table` | path, sheet? | rows of a csv or workbook sheet |
| `read_drawing` | path | parts lists and text of a slide-file drawing |
| `audit` | part_numbers? | findings per `consistency-checks.md`; everything when no part numbers are given |
| `read_skill_file` | path | a file of this skill |
| `list_directory`, `search_files`, `read_file` | | the general file tools; `read_file` also returns PDF text |
| `search_kb`, `get_status_and_history` | | rationale and history only, never a source of facts about a part |

Coming with builds: `get_build`, `trace_unit`, `diff_builds`.

## Changing records (proposal, then approval; not available yet)

Each adds a step to this request's one proposal and returns the diff so far. Nothing is written until an admin approves it.

| Tool | Input | Effect on commit |
|---|---|---|
| `issue_part_number` | class, description, make_buy, material_spec?, manufacturer?, manufacturer_pn?, short_name | Allocates the next number, adds the row, creates the folder |
| `update_part` | part_number, fields | Edits non-identity fields |
| `set_status` | part_number, status | Prototype, Released or Obsolete |
| `release_software` | part_number, version, binary_path, hash, what_changed | Sets the 800 or 900 software part's version, adds a rev history row, files the binary, hash and release notes, archives the previous release. Refuses if the hash does not match the binary |
| `bump_rev` | part_number, kind: design or print, what_changed, why | Updates rev or print iteration, adds rev history row, archives superseded files, renames incoming files |
| `set_bom_line` | parent, child, qty, unit?, item?, notes? | Adds or changes a line; bumps the parent's rev |
| `remove_bom_line` | parent, child | Removes a line; bumps the parent's rev |
| `set_source` | part_number, supplier, fields | Adds or edits a source row |
| `issue_document_number` | type, scope, title, location | Allocates and registers a document |
| `plan_build` | product, rev, qty_planned, purpose, run? | Allocates the build ID with status Planned, creates the folder and README |
| `set_build_quantity` | build_id, qty_planned | Planned builds only; regenerates the build BOM and any roll-up that includes it |
| `generate_build_bom` | build_id, spares_allowance | Writes `build-bom.csv` from the product BOM. Planned builds only. Keeps on_hand, unit_cost and supplier values already entered, matched by part number |
| `set_build_bom_values` | build_id, part_number, on_hand?, unit_cost?, supplier?, qty_per_unit_estimate? | Edits the person-entered columns of a build BOM row |
| `create_run` | name, build_ids | Creates the run folder and README and sets the run on each build |
| `generate_rollup` | run | Writes the purchasing roll-up from the run's build BOMs. Keeps on_hand, unit_cost and supplier values already entered |
| `open_build` | build_id | Runs the opening checks, freezes build BOM, baseline and release package, sets status Open |
| `log_print_job` | part_number, print_iteration, printer, filament, dried, qty, result | Allocates a job number; adds the row |
| `log_lot` | part_number, rev, qty_started, qty_good, qty_scrapped, inputs, process_values, test_results | Allocates a lot number; adds the row |
| `record_unit` | build_id, fields | Allocates a serial if none given; adds or updates the unit row |
| `add_deviation` / `add_issue` | build_id, text, part_number?, units? | Appends a numbered entry |
| `close_build` | build_id, outcome | Runs the closing checks, freezes the folder |
| `create_file` | path, template? or content | Creates a new file; refuses to overwrite |
| `edit_file` | path, edits | Edits a text file that is not a register and not frozen |
| `update_drawing_text` | path, title_block?, parts_list?, tools?, notes? | Rewrites text in a drawing source; sets its review flag |
| `move_file` | from, to | Rename or move, including into `archive/` |
| `update_document` | number, rev?, status?, title?, location?, what_changed | Edits the document register and adds a document history row |

Numbers are allocated on approval. A proposal shows the next free number as provisional, and later steps in the same proposal can use it.

## No approval needed

Derived outputs only, because they can always be rebuilt from the record:

- `regenerate_exports`: workbooks in `00_index/exports/`, BOM exports in assembly folders, indented BOMs, and workbook copies of build BOMs and roll-ups.
- `export_pdf` (path): PDF beside a drawing or document source. Reports failure plainly.
- Whitespace and blank-row clean-up in registers (check R8).

## Refused by the harness

Deleting anything; writing inside a closed build or any `release-package/`; editing native CAD, STEP, 3MF, board design or image files; overwriting an existing file with `create_file`; any path outside `engineering/`; uploading over, renaming or deleting a register by hand.

## Validation on approval

Number format and uniqueness; rev ordering; child exists and is not Obsolete; parent and child classes allowed together (see `bom-and-assemblies.md`); no BOM cycles; item numbers unique within a parent; Released revs immutable; file names agree with the register; build references resolve. A failed check rejects the whole proposal and names the row.

## After every approval

Orrery regenerates the exports and runs `audit` on the affected part numbers or build. Include its findings when you next report on them.
