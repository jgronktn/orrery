# Consistency checks

`audit` runs these and returns findings. Each finding has a check ID, severity, the paths and rows involved, and a proposed fix. Run it on the affected part numbers after every commit, on a product before opening a build, and across everything when asked whether the records are current.

Severity: **error** blocks opening a build; **warning** is reported; **info** is tidy-up.

## Registers

| ID | Check | Severity | Fix |
|---|---|---|---|
| R1 | Part numbers unique and match `CCC-NNNNN` with a valid class | error | Propose |
| R2 | No gaps caused by deleted rows; sequence per class is continuous | error | Report; never renumber |
| R3 | Required fields present for the class (rev for made parts; manufacturer or defining spec for bought parts) | warning | Propose |
| R4 | Material names a single material | warning | Ask |
| R5 | Every part number mentioned in any notes or rev history text exists and its description fits the mention | warning | Propose |
| R6 | Every non-initial rev in the parts master has a rev history row, and the latest row's "to" equals the current rev | warning | Propose |
| R7 | Sources: part exists; unit price equals pack price / pack quantity; each bought part in a BOM has a supplier, and a preferred one if it has several; supplier item matches the part's manufacturer part | warning | Propose or ask |
| R8 | Cells contain no stray whitespace; no blank rows inside a register | info | Auto-fix |

## BOMs

| ID | Check | Severity | Fix |
|---|---|---|---|
| B1 | Every child exists and is not Obsolete | error | Propose |
| B2 | No cycles; no invalid parents | error | Propose |
| B3 | Item numbers unique and continuous within a parent | warning | Propose |
| B4 | Quantity present; unit present when not ea | warning | Ask |
| B5 | Every assembly in the parts master has BOM rows; every Modify part has a made-from row | warning | Ask |
| B6 | No class 900 part under a non-900 parent; no document on a BOM; no version on a firmware line | error | Propose |
| B8 | Every finished product PCBA has a firmware child, or a note saying it carries none | warning | Ask |
| B9 | Every 900 parent's children are 900 or 500 parts or a reused product part | warning | Report |
| B7 | Every non-Obsolete part is used somewhere or is a top-level item or a fixture | info | Report |

## Files and folders

| ID | Check | Severity | Fix |
|---|---|---|---|
| F1 | Every part has its folder, and the folder name's number equals the register's | error | Propose |
| F2 | Every file in a part folder starts with that folder's part number | warning | Propose rename |
| F3 | Files carry the current rev; older revs are in `archive/` | warning | Propose move |
| F4 | Printed part has native CAD, STEP and a 3MF at the current print iteration | warning | Report |
| F8 | Software part folder: binary, hash file and release notes present at the register's version; the hash file matches the binary; older versions in `archive/` | warning | Report |
| F5 | Folders or files whose part number is not in the register | warning | Report |
| F6 | Exports in `00_index/exports/` and BOM exports in assembly folders match the registers | info | Auto-regenerate |
| F7 | Possible secrets, business documents or receipts inside the tree | error | Report path only |

## Drawings

| ID | Check | Severity | Fix |
|---|---|---|---|
| D1 | Every assembly has a drawing source and PDF | warning | Offer to create |
| D2 | The drawing is at the register's rev (today from its file name; the title block isn't checked yet). Behind means the new drawing is still to come | warning | Ask for the drawing |
| D3 | Parts list rows equal the assembly's BOM rows: same items, part numbers, descriptions, quantities | error | Propose table fix; flag balloons for a person |
| D4 | No class 900 item in the parts list; tools listed separately | warning | Propose |
| D5 | Notes refer to item numbers that exist | warning | Propose |
| D6 | PDF is not older than its source | warning | Re-export or report |
| D7 | Title of a shared subassembly names no single variant | info | Propose |

## Builds

| ID | Check | Severity | Fix |
|---|---|---|---|
| U1 | Every build folder has a `builds.csv` row and the required files; folder name agrees with the row | error | Propose |
| U2 | Baseline lists every part in the product's indented BOM as of opening | error | Report (frozen) |
| U3 | Release package contains each file the baseline implies; firmware hash equals the baseline's | warning | Report (frozen) |
| U8 | Firmware version in each unit row is a released version of the baseline's firmware part | warning | Report |
| U4 | As-built rows: serials unique across all builds; job and lot numbers exist in the logs; deviation references exist | error | Propose |
| U5 | Print log rows reference a real part, rev and print iteration | warning | Propose |
| U6 | Open build whose baseline differs from current revs | info | Ask how to treat remaining units |
| U7 | Closed build with open issues or units lacking a result or disposition | warning | Report |

## Documents

| ID | Check | Severity | Fix |
|---|---|---|---|
| C1 | Every numbered document in the register exists at its recorded location, and every numbered file found is registered | warning | Propose |
| C2 | Document folder matches its scope code | info | Propose move |

## Reporting

Group findings by severity, then by part number or build. For each, state what is wrong, the proposed fix, and whether it needs a person. Finish with what you fixed automatically. If there are no findings, say so in one line.

## Build BOMs and runs

| ID | Check | Severity | Fix |
|---|---|---|---|
| P1 | A Planned or Open build has a build BOM whose rows, revs and per-unit quantities follow from the product BOM at the build's product rev | error for Open, warning for Planned | Regenerate while Planned; report if Open |
| P2 | Build BOM arithmetic: total needed, with spares and to get follow from units and allowance; no unit cost on an assembly row | warning | Auto-fix arithmetic; propose removing the cost |
| P3 | Units in the build BOM header equal `qty_planned` in `builds.csv` | error | Ask which is right |
| P4 | Every build named in a run exists, and every build row naming that run is listed in the run README | warning | Propose |
| P5 | Roll-up units per product equal `qty_planned`, and each quantity column equals that product's build BOM per-unit totals | error | Regenerate |
| P6 | A roll-up row with to_get above zero and no preferred source | info | Report |
| P7 | Strap table agrees between firmware README, PCBA pointer files and fixture pass criteria | warning | Report |
| P8 | Two PCBAs sharing a bare PCB name the same bare PCB part and rev | warning | Report |
