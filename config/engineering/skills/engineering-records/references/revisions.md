# Revisions

## Three levels of change

| Change | What bumps | Example |
|---|---|---|
| Geometry or material of a made part | Design rev (X0 -> X1) | Thicker snap tab; PETG to ASA |
| Print recipe only (slicer settings, printer, orientation) | Print iteration (X1.1 -> X1.2) | 4 walls instead of 3; moved to another printer |
| BOM lines of an assembly | That assembly's rev, once per approved change however many lines it touches. Filling in a new assembly's first BOM bumps nothing | O-ring swapped: the probe subassembly revs |
| A new software release | The 800 part's version. No parent revs | Firmware v1.4.1 -> v1.4.2 |
| Supplier, price, link | Nothing. Edit sources | New distributor for the same manufacturer part |
| Manufacturer part of a bought item | New 500 number unless fully interchangeable and approved as an alternate | Different brand of cell |

Prototype revs are X0, X1, X2. At design release the series switches to A, B, C and status becomes Released.

A design rev bump resets the print iteration to `<rev>.1`.

Material is part of the design. "PETG/PLA" is not a valid material: one rev, one material.

## New number or new rev

- Status Prototype: bump the rev, even for large changes.
- Status Released: a change that breaks interchangeability with what is already built needs a new part number. Otherwise bump the rev.

## Roll-up

A rev change affects only the assembly whose own BOM list changed. Parents further up keep their revs. The build baseline records which rev of every part went into a build, so nothing is lost.

A finished PCBA revs when its SMD-only board revs or a hand-fitted part changes. It does not rev when the firmware it carries is released at a new version: the BOM line points at the 800 part number only, and the version used is recorded in the build baseline and per unit.

A software release still gets a rev history row (from version, to version, what changed, why), and its superseded files move to `archive/` like any other part. The SMD-only board's rev follows the board design project.

## What a rev bump touches

1. Parts master row: rev and, if printed, print iteration.
2. Rev history: one row (date, part, from, to, what changed, why, first build used). First build used is filled when a build first includes it.
3. Files in the part folder: superseded files move to `archive/`; new files carry the new rev in their names.
4. For an assembly: its BOM file, its drawing source and exported PDF.
5. Any open build that planned to use the part: flag it; do not change a baseline already frozen.

Printed parts carry the part number and design rev debossed on a hidden face. The print iteration is tracked on the bag label and in the print log, not on the part. When the design rev changes, remind the person to update the marking in CAD.

## Registers and logs

Registers and logs are not revisioned. Procedures and templates are: 0.x draft, 1.0 released. A new rev of a numbered document updates its row in the document register and adds a row to the document history.
