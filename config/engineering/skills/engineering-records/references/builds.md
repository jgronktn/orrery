# Builds

## A build

One build produces one top-level part number at one rev. Two variants in the same week are two builds. `builds.csv` holds one row per build: build_id, product, product_rev, qty_planned, qty_completed, opened, closed, status (Planned, Open, Closed), run, notes.

A build is Planned from the moment its ID is issued until its baseline is frozen. While Planned, its quantity, its build BOM and the revs it will use may still change. Opening it freezes them.

Folder: `<build-id>_<product>_<rev>_<yyyy-mm>/`, e.g. `B-0003_100-00001_X0_2026-11/`.

```
README.md            purpose, quantity, dates, outcome
build-bom.csv        this build's BOM with quantities (see Build BOM)
baseline.md          what this build is defined as
release-package/     frozen copies as built
as-built-log.csv     one row per unit
deviations.md        differences from the baseline
test-results/        per-unit measurements
issues.md            problems found and their disposition
photos/              or a link file to where they are stored
```

## Opening a build

1. Check the product's BOM tree: every part exists, is not Obsolete, and has its current files present.
2. Run `audit` on the product. Unresolved errors block opening; warnings are listed in the README.
3. Write `baseline.md`: build ID, product and rev, then the rev (and print iteration) of every part in the indented BOM, the rev of each governing document, the part number, version and hash of each firmware image, backend and app versions, and the rev of each fixture used together with its software version.
4. Fill `release-package/` with copies: indented BOM, every assembly drawing PDF in the tree, STEP and 3MF for each printed part, and each firmware binary with its hash, copied from the 800 part folder. The hash must equal the one in that folder.
5. Create the other files from templates.

From this point the baseline and release package are frozen.

## During a build

- **Print jobs** go in the print log, which runs across all builds: job number, date, part, design rev, print iteration, printer, filament brand, colour and spool or lot, dried or not, quantity, result.
- **Lots** for batch-made shared subassemblies (for example a batch of probes cured together) go in the lots log, with the fields under "Lots in detail" below.
- **Units** go in the as-built log: serial, build ID, board serial and device ID, print job numbers, subassembly lot numbers, firmware version flashed, lock state of any one-time-programmable settings, test result, deviation reference, disposition.
- **Deviations**: any substitution, rework or hand modification, numbered D-01 upward and referenced from the unit rows it affects.
- **Issues**: each tied to a part number, with evidence and a proposed fix.

Serial numbers are sequential and carry no meaning; the as-built log maps them to build and product.

Never record a key, credential or secret. Record that provisioning happened and the device ID.

## Closing a build

1. Every unit row has a test result and a disposition.
2. Every issue is either linked to a rev change (a rev history row) or closed with a reason.
3. `qty_completed` is filled and the README states the outcome.
4. Fill "first build used" in rev history for revs first used here.
5. Set status Closed. The folder is now frozen; later corrections go in `addendum-<date>.md` inside it, the only file that can still be added.

## "Is this build up to date?"

For an open build, compare the baseline to the registers. A part that has revved since the baseline is not an error: report it and ask whether remaining units should move to the new rev (a deviation) or stay on the baseline.

## Product BOM and build BOM

These are two different things. Never treat one as the other.

| | Product BOM | Build BOM |
|---|---|---|
| What it is | The design: what one unit is made of | The plan and record of what one build needs |
| Tied to | An assembly part number and rev | A build ID |
| Quantities | Per parent, for one unit | Per finished unit, times units built, plus spares |
| Extra columns | None | On hand, to get, unit cost, line cost, supplier |
| Source | `bom-lines` in `00_index/` | Generated from the product BOM |
| Changes | When the design changes; the assembly revs | While the build is Planned; frozen when it opens |

`build-bom.csv` columns: level, item, part_number, rev, description, make_buy, qty_per_unit, unit, total_needed, with_spares, on_hand, to_get, unit_cost, line_cost, supplier, notes.

- `qty_per_unit` is the quantity in one finished unit, multiplied through every parent, not the per-parent quantity from the product BOM.
- `total_needed` = qty_per_unit x units to build. `with_spares` = total_needed x (1 + spares allowance), rounded up. `to_get` = with_spares - on_hand, never below zero.
- A row with quantity AR carries AR through and is left out of totals until a person enters an estimate.
- Enter unit cost only on parts that are bought or made from stock, never on assemblies, or cost is counted twice.
- The header of the file records build ID, product, rev, units to build and spares allowance.

A person may keep a workbook copy (`build-bom.xlsx`) for working. The CSV is the record. When asked to prepare a build BOM, generate it from the product BOM with the tool; never copy quantities by hand.

## Runs

A run groups builds that are planned, purchased and built together, usually several products sharing parts. A run is not a build and has no build ID.

```
02_builds/runs/<yyyy-mm>_<short-name>/
  README.md               the builds in the run, what they share, status checklist, dated decisions
  purchasing-roll-up.csv  one row per part across every build in the run
```

Roll-up columns: part_number, description, make_buy, one qty_per_unit column per product in the run, total_needed, with_spares, on_hand, to_get, unit_cost, line_cost, supplier, notes. It has no hierarchy. A part used by more than one product appears once.

The roll-up is derived: each quantity column must equal the sum of that part's `qty_per_unit` in that product's build BOM, and the units per product must equal `qty_planned` in `builds.csv`. When a build's quantity or BOM changes, regenerate the roll-up and say which totals moved.

Each build row in `builds.csv` names its run. A build may belong to no run.

## Lots in detail

A lot is a group of identical items made together under the same conditions. Record one whenever a batch process could vary and the items go into more than one unit: potted and cured probes, a session of hand-finished or coated boards.

| Group | Record |
|---|---|
| Identity | Lot number, part number and rev, date, quantity started |
| Inputs | Supplier lot or date code and expiry of each material with a shelf life, print job numbers of printed parts used, stock batch, fixture rev |
| Process | The values the drawing specifies, as achieved, not as targeted: times, temperatures, anything unusual |
| Results | Quantity good and scrapped, test and inspection results |

Purchased materials do not get lot entries of their own; their supplier lot or date code is an input on the lots that use them. A print job is already a lot and is not entered twice.

When a unit shows a defect, use its lot to list every other unit sharing that lot, and report them.
