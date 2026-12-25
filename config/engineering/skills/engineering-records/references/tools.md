# Tool interface

These are the tools the harness provides. Names and fields are the contract; implementation is the harness's.

Paths are relative to the document store, so they start with `engineering/`. Record tools never touch anything outside it.

**What works today:** everything under "Reading" and "Changing records". What's under "Not available yet" comes later. If asked for one of those, say that you can't do it yet, and don't claim it was done.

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
| `check_drawing` | part_number | how an assembly's current drawing differs from its BOM |
| `audit` | part_numbers? | findings per `consistency-checks.md`; everything when no part numbers are given |
| `get_builds` | name? | builds with their quantities, spares and run; a total for each shopping list; everything counted in stock |
| `shopping_list` | name, or what_if: product, qty, spares, part_spares? | what a build or run takes, costs and still needs, and what information is missing. `what_if` saves nothing |
| `review_list` | part_number? | what's still to go through: progress per product, or one product's assemblies in working order |
| `read_skill_file` | path | a file of this skill |
| `list_directory`, `search_files`, `read_file` | | the general file tools; `read_file` also returns PDF text |
| `search_kb`, `get_status_and_history` | | rationale and history only, never a source of facts about a part |

Coming later: `trace_unit`, `diff_builds`.

## Changing records (proposal, then approval)

They refuse until you've read `SKILL.md` in this reply. Each adds a step to this reply's one change and returns the whole change so far. Nothing is written until an admin approves it, so never say that it's done: say it's prepared and waiting for approval. `REFUSED` means the step was not added; the text says why.

| Tool | Input | Effect on approval |
|---|---|---|
| `issue_part_number` | part_class, description, make_buy, short_name?, material_spec?, manufacturer?, manufacturer_pn?, printed?, existing_folder? | Allocates the next number, adds the row, creates the folder. `existing_folder` registers a folder that has no row |
| `update_part` | part_number, fields, correction? | Edits a part's row. Not the rev, status or number |
| `bump_rev` | part_number, what_changed, why, kind: design or print, to_rev? | Next rev or print iteration, a rev history row. Old files go to `archive/` once their replacement is in the folder |
| `set_status` | part_number, status, why? | Prototype, Released or Obsolete |
| `change_bom` | parent, lines, remove, why, correction? | Changes to one assembly's BOM. The assembly gets one new rev, unless it's a correction or its first BOM. Call it twice in one change for corrections and design changes |
| `set_source` | part_number, supplier, fields | Adds or edits a supplier, or corrects its name; works out the unit price. A pack can be a length or volume ("100 ft") |
| `set_history` | part_number, to_rev, what_changed?, why?, on?, belongs_to? | Fills in or corrects a rev history row. No rev changes |
| `mark_checked` | part_numbers | Records that a person confirmed these records today |
| `issue_document_number` | doc_type, scope, title, location? | Allocates and registers a document |
| `update_document` | number, rev?, what_changed?, status?, title?, location? | Edits the document register; a new rev adds a document history row |
| `tidy_folder` | part_number, renames?, archive? | Renames files to the rules, archives superseded ones, creates a missing folder |
| `plan_build` | product, qty, spares, part_spares?, run?, month?, purpose? | Issues a build ID, with a folder and a shopping list. Always ask for the spares |
| `change_build` | build_id, qty?, spares?, part_spares?, run?, leave_run?, cancel? | Changes or cancels a Planned build |
| `set_on_hand` | counts: part_number, qty, received? | Records what's in stock |
| `buy_board_component` | board, component, qty, paid?, supplier?, per_board?, bought? | Records components bought ahead for a board, and adds them to its cost |
| `count_board_component` | board, component, left | Records how many of those are left |
| `set_estimate` | parent, child, estimate | Roughly how much an "as required" line takes, for purchasing. No new rev |
| `replace_pending_change` | change_id, keep_steps? | Starts from a change that's still waiting, to add to it or correct it |
| `drop_change` | | Discards this reply's steps |

Numbers and build IDs are allocated on approval. A change shows the next free number as provisional, and later steps in the same change can use it.

One change per part at a time: while a change to a part is waiting for approval, a second one to the same part is refused. Add to the first with `replace_pending_change`.

An approval is refused if the records it touches have moved on since it was prepared. Prepare it again from the records as they are.

## Not available yet

| Tool | Input | Effect on approval |
|---|---|---|
| `release_software` | part_number, version, binary_path, hash, what_changed | Sets the 800 or 900 software part's version, adds a rev history row, files the binary, hash and release notes, archives the previous release. Refuses if the hash does not match the binary |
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

## No approval needed

Derived outputs only, because they can always be rebuilt from the record:

- `00_index/exports/engineering-records.xlsx`: parts, suppliers, indented BOMs, histories, documents, builds and stock in one workbook, made again with every approved change. BOM exports in assembly folders come later.
- The files in the folders of planned builds and runs, made again whenever an approved change affects them.
- Coming later: `export_pdf` (path), a PDF beside a drawing or document source.

## Refused by the harness

Deleting anything; writing inside a closed build or any `release-package/`; editing native CAD, STEP, 3MF, board design or image files; overwriting an existing file with `create_file`; any path outside `engineering/`; uploading over, renaming, moving or deleting a register or an export by hand.

## Validation on approval

Number format and uniqueness; rev ordering; child exists and is not Obsolete; parent and child classes allowed together (see `bom-and-assemblies.md`); no BOM cycles; item numbers unique within a parent; Released revs immutable; file names agree with the register; build references resolve. A failed check rejects the whole proposal and names the row.

## After every approval

Orrery remakes the workbook and runs `audit`. What it newly found is shown to the approver and given to you with the change's status; include it when you next report on those parts.
