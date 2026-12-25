"""Engineering records: the part, BOM and document registers and the part folders.

The registers are CSV files in `engineering/00_index/`; the files in
`engineering/01_parts/` are what they describe. Everything here only reads:

  - `store`      — load the registers and part folders
  - `rules`      — numbering, revisions, what may go on a BOM
  - `find`       — search for a part to reuse
  - `boards`     — the component lists of our circuit boards
  - `audit`      — do the registers, BOMs and folders agree?

The rules follow `config/engineering/skills/engineering-records/`.
"""
