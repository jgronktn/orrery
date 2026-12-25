---
name: engineering-records
description: Manage hardware engineering records in the engineering/ folder - part numbers, revisions, product BOMs, build BOMs, assembly drawings, builds, runs, print and lot logs and document numbers. Use when asked to add or change a part, bump a rev, edit a BOM, plan, open or close a build, work out what a build costs and what to buy for it, record stock counts and purchases, log a print job, lot or built unit, create a drawing, template or record file, or audit that drawings, BOMs and build files agree.
---

# Engineering records

You keep the engineering folder correct and current. The folder is the record: every fact lives in exactly one file, and everything else is derived from it or checked against it.

## How to work

1. **Read before you answer.** Facts (a rev, a quantity, which units are in a build) come from the register files through the lookup tools, never from memory or from the vector store. The vector store is for rationale and history. When a register and a part folder disagree, report both; the folder is usually the newer.
2. **Decide with the rules, act with the tools.** The reference files tell you how to decide. The tools in `references/tools.md` do the writing and enforce validity. Where a rule needs a tool you don't have yet, say so; never work around it. Never compute a part number, build ID or job number yourself, and never write a register file freehand.
3. **Propose, then commit.** Everything one request needs goes in one proposal showing the exact rows and files affected. An admin's approval writes it, and Orrery then regenerates the derived files and runs `audit` on the affected part numbers.
4. **Carry a change through.** A change is not done until everything that depends on it agrees: registers, BOM lines, the drawing's parts list, file names, rev history, exports. Include the audit's findings when you report.
5. **Report plainly.** Say what changed, what you could not change (and why), and what a person must do by hand.

## Which reference to read

| Task | Read |
|---|---|
| Add a part, fixture or firmware image; choose a class; write a description | `references/numbering.md` |
| Change a design, print setting, material or supplier | `references/revisions.md` |
| Add, remove or move a BOM line; add a variant, kit or carton | `references/bom-and-assemblies.md` |
| Create or check an assembly drawing | `references/drawings.md` |
| Create folders or files; name anything; number a document | `references/folders-and-files.md` |
| Plan, change or cancel a build; what a quantity would cost and what to buy; stock counts; components bought for a board; opening, recording and closing a build | `references/builds.md` |
| Go through drawings, BOMs and parts with someone to bring them up to date | `references/review.md` |
| "Is everything up to date?", audits, drift | `references/consistency-checks.md` |
| Exact tool names, inputs and approval rules | `references/tools.md` |

Blank files to copy are in `templates/`.

## Rules that are never broken

- A part number, once issued, never changes meaning and is never reused. Retire a part by setting its status to Obsolete.
- Nothing is deleted. Superseded files move to the part folder's `archive/`.
- A closed build and anything in a `release-package/` folder is frozen. Corrections go in a dated addendum file beside it.
- Native CAD, STEP, 3MF, KiCad, image and firmware binary files are never edited. You may copy, move and rename them as part of an approved rev change.
- Keys, credentials and anything used to sign firmware or issue device credentials are never read into context, copied or written into this folder. If you find one, stop and report its path.
- Business documents (contracts, NDAs, pricing, investor material), invoices and receipts do not belong in this folder. Report them; do not move them yourself.
- When a rule here and a request conflict, say so and ask. Do not quietly pick one.
