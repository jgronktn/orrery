# Builds

Planning a build and buying for it work today. Opening a build, and everything after it, comes later: if asked, say that you can't do it yet.

## What a build is

One build makes one assembly, normally a finished product (100), in one quantity. Two variants in the same week are two builds. `builds.csv` holds one row per build: build_id, product, product_rev, qty_planned, spares, qty_completed, opened, closed, status (Planned, Open, Closed, Cancelled), run, purpose, folder, notes.

A build is Planned from the moment its ID is issued until it's opened. While Planned it has no product rev of its own: its files follow the current BOMs, and are made again whenever an approved change affects them. Opening it fixes the revs. A cancelled build keeps its ID, which is never used again.

```
02_builds/
  builds.csv, on-hand.csv, board-components.csv     the registers
  <build-id>_<product>_<yyyy-mm>/                   e.g. B-0003_100-00001_2027-01
    README.md            what it is, how many, spares, run
    build-bom.csv        everything in it, multiplied out
    shopping-list.xlsx   what to buy and make (only when it has no run)
  runs/<yyyy-mm>_<short-name>/
    README.md            the builds in it
    shopping-list.xlsx   what to buy and make for all of them together
```

Orrery makes the files in these folders (and `purchasing.csv`, the same list for programs to read). Nobody edits them.

## Planning a build

1. **What-if first.** "What would 25 cost?" and "what would I need to buy?" are `shopping_list` with `what_if`. Nothing is saved and no approval is needed. To compare quantities, call it once for each.
2. **Ask how many spares, every time.** Spares are extra parts bought in case some are lost or damaged. Ask before a what-if and before planning, unless they've said: "How many spares should I include: a percentage, a number of extra units, or none?" There is no default. They may want different spares for some parts (20 more screws, no extra boards).
3. **`plan_build`** once they want it kept. If several builds are to be bought for together, give them the same run in one change. Don't ask about a purpose, month or notes they didn't mention.
4. **Report** the build ID as provisional, what it comes to, and what's missing.

`change_build` changes the quantity, the spares or the run of a Planned build, or cancels it.

## Reading a shopping list

- `needed` is the quantity in one finished unit, multiplied through every level, times the units. `with_spares` adds the spares. `to_get` takes off what's in stock.
- `to_spend` is whole packs, at least the minimum order. `material_in_one_unit` is only the material that ends up in a unit, so the two never match. Say which you're giving.
- Neither includes printing material, postage, tax or labour.
- **When `missing_information` isn't empty, both totals are too low.** Say so beside the number, name the biggest gaps, and offer to record them: a supplier and price (`set_source`), a pack size with its unit ("100 ft"), or how much an "as required" line takes (`set_estimate`).
- When a part has several suppliers and none is preferred, the cheapest is used. Say so if it matters.
- A part in more than one build of a run appears once, added up.

## Stock

`on-hand.csv` holds one count per part, for all builds. Each build takes what it needs from it in build ID order, so two lists never count the same screws. A what-if comes after the planned builds.

- Record counts with `set_on_hand`. For packs, look up the pack size and give the pieces; if a pack was opened, ask for the number of pieces.
- "Arrived" or "received" adds to the count (`received`). "I have" or "there are" replaces it.
- A finished subassembly can be counted too. Its parts are then not bought.
- A part that was never counted is bought in full. Say so if the list looks too long because of that.
- Counts don't go down by themselves when something is built. If an old count matters, ask for a new one.

## Circuit boards

Boards arrive from the board maker with their components on, so a board is one line with one price per board. Record that price with `set_source` on the bare-named PCBA that arrives, not on an assembly built from it.

Sometimes components are bought ahead for a board and paid for separately. When someone says they bought components, record it with `buy_board_component` against the board they're for; ask which board if they don't say and more than one could be meant. Their cost is added to that board's, and the shopping list shows if there aren't enough of them for the boards to be ordered. After boards were made, `count_board_component` records what's left.

## Product BOM and build BOM

These are two different things. Never treat one as the other.

| | Product BOM | Build BOM |
|---|---|---|
| What it is | The design: what one unit is made of | What one build needs |
| Tied to | An assembly part number and rev | A build ID |
| Quantities | Per parent, for one unit | Per finished unit, and times the units built |
| Source | `bom-lines` in `00_index/` | Made by Orrery from the product BOM |
| Changes | When the design changes; the assembly revs | By itself while the build is Planned; fixed when it opens |

`build-bom.csv` columns: level, item, part_number, rev, description, make_buy, qty_per_unit, unit, total_needed, notes. Spares, stock and prices are on the shopping list, where a part used in several places is added up.

# Later: opening, recording and closing

Not available yet. This is how it will work.

A build that has been opened also holds:

```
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
