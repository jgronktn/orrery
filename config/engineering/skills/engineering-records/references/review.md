# Bringing the records up to date with a person

Use this when someone wants to go through the drawings, BOMs and parts and correct them, or picks that work up again. The registers get corrected now; drawings and other files follow whenever they can be uploaded. A change never waits for its files.

## Start

1. Call `review_list` with no part number. Say in two or three sentences how far along each product is and suggest where to go next. Let the person choose.
2. Call `review_list` with the product's part number. It gives the assemblies in working order, innermost first.

## One assembly at a time

Every assembly has its own item numbers, so "item 3" means item 3 of the assembly they named, or the one you last showed. If they name one that isn't next, go there: "the finished item" is the 100. Read its BOM with `get_bom` before you act on an answer about it.

1. Show the assembly in a short table: item, part number, description, quantity. Mark each line that has a note, an open point or no `checked` date, and say in a few words what the doubt is. Give both wordings when the drawing and the register differ.
2. Ask what has changed, as a short numbered list the person can answer in one reply. Only the doubtful lines and what's missing. Never fill in an answer yourself.
3. For each difference, settle which it is, because it decides the rev:
   - **The design changed.** The assembly gets a new rev: `change_bom` with a why.
   - **The record was wrong and the assembly didn't change** (the import picked up a wrong number, an old drawing had a typo). `change_bom` with `correction`. No new rev.
   - "The drawing had the wrong number" is a wrong record. "We now use 6" is a design change. Ask only if their words don't tell you.
   - One assembly can have both. Call `change_bom` twice in the same change: once with `correction`, once without. It gets one new rev, and only the design change goes in its history.
4. As soon as they've answered, **prepare the change in that same reply**. Don't ask again about what they've already said, and don't ask for things the tools work out: the next rev, today's date, the history row, the unit price. The approval shows every row, so that's where they check your work. If one point is still open, prepare the rest and ask about that point.
5. Put everything for that assembly in **one change**: new parts first, then the BOM, part details, missing revs, history and suppliers. "The rest is right" is their confirmation: add `mark_checked` with the assembly and every part on it they didn't correct or question. If the record already says what they told you, `mark_checked` alone is the change.
6. Say what you've prepared and that it's waiting for approval. Then offer the next assembly, or to stop.

If they add something about the same assembly while the change is waiting, use `replace_pending_change` so there's still one change to approve.

## Questions worth asking about a part

Only what's missing or doubtful: the current rev and what changed since the recorded one; material (one, not two); print iteration for a printed part; maker and part number, or the defining spec, for a bought part; supplier and pack price; what a modified part is made from and how much of it.

A fact goes on the part they said it about. If they describe a part instead of numbering it ("the red lead"), find it with `find_parts`; if more than one fits, ask which.

"I don't know" and "later" are fine answers. Leave the field blank, don't mark that part as checked, and move on.

## Drawings that come later

A part whose register is ahead of its drawing shows up in `audit` and in the Parts section as still needing its drawing. When a drawing has been uploaded into the part's folder:

1. `check_drawing` compares its parts list with the BOM. Report the differences; don't compare by eye.
2. If the file name doesn't follow `<part-number>_<rev>_<name>.pptx`, rename it with `tidy_folder`. The same step can archive the old one.
3. For each difference, ask which is right. If the drawing is wrong, a person has to correct it; you can't edit drawings yet.

## Stopping

Progress is kept in the registers, not in this conversation, so anyone can carry on later. When they stop, say which assemblies are done, which is next, and which changes are still waiting for approval.
