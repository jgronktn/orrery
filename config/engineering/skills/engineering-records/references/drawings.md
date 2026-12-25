# Assembly drawings

## What a drawing is

One drawing per assembly, numbered with the assembly's part number, showing one level only: the assembly's direct children. A subassembly appears on its parent's drawing as a single ballooned item.

Source is a slide file made from the drawing sheet template; the released copy is a PDF beside it:

```
200-00002_X0_assembly-drawing.pptx
200-00002_X0_assembly-drawing.pdf
```

## Required content

| Element | Rule |
|---|---|
| Title block: part number | Equals the assembly's part number and the file name |
| Title block: rev | Equals the assembly's rev in the parts master |
| Title block: title | Product or scope, then the assembly's description. No variant name on a shared subassembly |
| Title block: date | Date of this rev |
| Parts list | Exactly the assembly's rows in bom-lines: item, part number, description, qty. Descriptions identical to the parts master |
| Balloons | One per item number, pointing at one instance. Items with qty AR may have no balloon |
| Tools | Class 900 items in a separate list labelled Tools, ballooned T1, T2. Never in the parts list |
| Notes | Numbered build steps that refer to items by item number in brackets, e.g. "(3)". Include cure times, temperatures with units, orientation, and any check or test that gates the next step |
| Views | Labelled A, B, C when they show a sequence, and referenced from the notes |

A multi-part fixture (a 900 assembly with a BOM) gets an assembly drawing by the same rules, with its own children in the parts list. A firmware line has no balloon; name the image in a note at the step where it is flashed, and refer to the build baseline for the version.

A Modify part (class 400 made from a 500) gets a modification drawing instead: the same sheet, showing dimensions of the alteration, with the made-from part named in the notes.

## What you can and cannot do

You can read and write the text of a drawing source: title block fields, the parts list table and the notes.

You cannot see or redraw the image or place balloons reliably. When a BOM change adds, removes or renumbers items, update the parts list and title block, then report exactly which balloons and which view a person must redo. Mark the drawing as needing review until they confirm.

You cannot export the PDF unless the export tool reports success. If the PDF is older than its source, report it as stale.

## Creating a new drawing

1. Confirm the assembly exists and has BOM rows.
2. Copy the template into the assembly's folder with the correct name.
3. Fill the title block and parts list from the registers.
4. Draft the notes as build steps from the BOM order, and mark each step you have inferred so the person can correct it.
5. Leave the image placeholder in place and tell the person the drawing is ready for the image and balloons.
