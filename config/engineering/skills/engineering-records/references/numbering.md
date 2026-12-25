# Part numbering

## Format

`CCC-NNNNN`: a three-digit class and a five-digit sequence, issued in order within the class. The number carries no other meaning. Product, material, colour and variant go in the description.

| Class | Holds | Test |
|---|---|---|
| 100 | Finished items: complete sensor, packaged kit, master carton | Could it be handed over as a complete thing? |
| 200 | Subassemblies: intermediate builds | Incomplete on its own, but built, tested or stocked as a unit |
| 300 | PCBAs, each stage that is stocked | A circuit board with parts on it |
| 400 | Custom mechanical parts: printed, molded, machined, or a purchased part that has been altered | Made or altered to our definition |
| 500 | Purchased parts and materials, used as bought | A catalog item |
| 700 | Labels, packaging, printed inserts | |
| 800 | Software loaded onto a product: firmware images | A file that is flashed or installed on the device |
| 900 | Jigs, fixtures, tools, and everything that exists only for them | Used to build or test, never shipped |

The next number in a class is one past the highest used in the register or the part folders. Gaps are never refilled.

One number pool serves every product. Never issue a second number for a part that already exists because another product uses it. Search with `find_parts` before proposing a new number, and offer what you find.

## Choosing between a new part, an assembly and a note

Apply in order:

1. **Is something being joined to something else** (soldered, glued, crimped, pressed in)? It is an assembly.
   - Prepared ahead and stocked as a unit: issue a 200 (or 300 for a board stage) with the joined items as children.
   - Just a step in a larger build done in one sitting: no new number. The parts are lines on the parent BOM and the order goes in the drawing notes.
2. **Is one purchased part being altered** (cut, bent, stripped, drilled, trimmed)? Issue a 400 with Make/buy = Modify, and a single "made from" child pointing at the 500 part. Quantity of the child may be a length.
   - Exception: cut-to-suit at assembly with no controlled dimension gets no number. List the bulk item on the BOM with quantity AR and put the instruction in the notes.
3. **Is the item only being checked** (inspected, tested, measured)? No new number. That is a status recorded against a serial or lot.
4. **Does it add material or content** (through-hole parts, conformal coating, firmware)? It is a new stage and gets its own number if the earlier stage is ever stocked. A finished PCBA and the SMD-only board it is made from are two 300 numbers; the finished board's children are the SMD-only board, each hand-fitted part and each applied material.

## Boards (class 300)

- Each stage of a board that is stocked is its own 300 number: the bare PCB if recorded, the SMD-only assembly as received, and the finished board after hand-fitted parts, coating and firmware.
- Two different populations of one PCB are two PCBAs with two numbers. They are not interchangeable. The shared bare PCB is one number, described "PCB, bare, ...", and is a child of both.
- A layout change revs the bare PCB and every PCBA built on it. A component change on one population revs only that PCBA.
- Generate each population's component list from the one board design project; never keep two hand-maintained copies.
- When boards identify themselves to firmware by strap pins, the strap table (pin states, product, board part number, reserved combinations) is part of the product definition. It is recorded in the firmware repository's README, in each PCBA's pointer file, and in the test fixture's pass criteria, and all three must agree.

## Fixtures (class 900)

Anything that exists only for a fixture is a 900: the complete fixture, its printed or machined parts, a custom board made for it, and its software. Purchased parts in a fixture are ordinary 500 parts from the shared pool.

- A one-piece fixture is a single 900 number with no BOM.
- A multi-part fixture has a 900 number for the complete fixture, which is the parent of its own BOM and has its own assembly drawing.
- A fixture board is a 900, not a 300. Fixture boards numbered 300 before this rule keep their numbers, because a number never changes meaning. Put "PCBA" first in its description. It is otherwise handled as a PCBA: rev follows its board design project, and an SMD-only stage and a hand-finished stage are two 900 numbers.
- Printed fixture parts follow the rules for printed 400 parts: design rev, print iteration, CAD, STEP and 3MF, print log rows.
- A product part reused in a fixture (for example a known-good product board as a reference unit) keeps its own number and appears as a child on the fixture BOM.

## Software (class 800)

Each firmware image that is loaded onto a product gets an 800 number. Variants get separate numbers only if they are separate binaries. One binary that detects its board at run time is one 800 number, listed as a child of every board it runs on, and its description names the family, not one board. Separate codebases are separate images with separate numbers and independent versions.

- The number identifies the image; the release is identified by its version or tag from the source repository. Software does not use X or letter revs. The parts master rev column holds the current released version.
- Fixture software is a 900, with the same version rule.
- Apps and backend services are not loaded onto the device and get no part number; they are recorded by version in build baselines.

Two items that are not interchangeable never share a number. Two lengths or colours of cut wire are two parts.

## Parts master columns

| Column | Rule |
|---|---|
| part_number | Issued by tool only |
| description | Noun first, then key specs, sentence case: "Screw, thread-forming, flat head, M3 x 20". Must be identical wherever it appears |
| rev | Design rev for made items. Released version for software. Empty for 500 parts |
| print_iteration | Only for printed parts, e.g. X1.2 |
| make_buy | Make = built to our design, whoever builds it. Buy = catalog item. Modify = altered purchased part |
| status | Prototype, Released, Obsolete. Released means qualified for reuse, for bought parts too |
| material_spec | Material and process for made parts; defining spec for bought parts (an O-ring needs its size) |
| manufacturer, manufacturer_pn | Identity of a bought part. A different manufacturer's item is a different part unless qualified as an alternate |
| folder | Path of the part folder |
| notes | Rationale and cautions. No supplier order numbers; those live in sources |
| checked | The day a person last confirmed the row (and, for an assembly, its BOM). Set only by `mark_checked` |

Never delete a row. Empty cells are empty, not a space.

## Sources

One row per part per supplier: supplier, supplier order number, link, pack price, pack quantity, unit price (pack price / pack quantity), minimum order, lead time, preferred, last checked. Purchases, invoices and receipts are not recorded here.

For made parts a source row names who makes it (in-house, the board house, the molder) and the quoted price.
