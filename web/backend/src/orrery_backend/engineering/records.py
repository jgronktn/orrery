"""Carry out an approved change to the engineering records.

The only code that writes the registers once they've been imported. All or nothing:
the change is worked out again from the records as they are now, everything is written
and committed together, and if any of it fails everything is put back."""
from __future__ import annotations

import logging
import os
import subprocess
import uuid
from collections.abc import Callable
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from orrery_lib import filestore
from orrery_lib.records import build_files, changes, store
from orrery_lib.records.audit import ERROR, WARNING, audit
from orrery_lib.records.changes import ChangeRefused, Plan, RecordChange
from orrery_lib.records.exports import WORKBOOK, workbook

from .. import commit_path
from ..models import Project, ProposalRecord, User
from ..permissions import can_see_function

FUNCTION = "engr"
AGENT = "engineering"
_MAX_FINDINGS = 12
_STATUS_WORDS = {"pending": "waiting for approval", "executed": "made", "failed": "failed, nothing changed"}
_REPLACED = "Replaced by a newer version of the same change."
_log = logging.getLogger("orrery.records")


def carry_out(db: DbSession, proposal: ProposalRecord, approver: User) -> None:
    """Make the change and record the outcome on the proposal. Commits."""
    notes: list[str] = []
    try:
        if proposal.agent_id != AGENT:
            raise ChangeRefused("only the engineering agent can change the engineering records")
        change = RecordChange.model_validate(proposal.payload)
        with filestore.write_lock():
            now = store.load()
            known = {f.message for f in audit(now)}
            plan = changes.plan_approved(now, change, date.today())
            written, moved = _write(plan, _message(plan, approver), proposal.user, notes)
    except Exception as exc:  # noqa: BLE001 - recorded on the proposal, shown to the approver
        if not isinstance(exc, (ChangeRefused, store.NoRegisters)):
            _log.exception("record change %s failed", proposal.id)
        proposal.status, proposal.error = "failed", f"Nothing was changed. {exc}"
        proposal.decided_at = datetime.now(timezone.utc)
        db.commit()
        return

    # The records are saved, whatever happens from here on.
    proposal.status, proposal.error = "executed", None
    proposal.decided_at = datetime.now(timezone.utc)
    proposal.summary = plan.preview.summary  # numbers may differ from the provisional ones
    result = {"preview": plan.preview.model_dump(mode="json"), "findings": []}
    proposal.result = result | {"notes": notes}
    db.commit()
    try:
        fresh = [f.message for f in audit(store.load()) if f.severity in (ERROR, WARNING) and f.message not in known]
        for old, new in moved:
            commit_path.follow_move(db, old, new)
        db.commit()
        commit_path.catalog_files(db, written, function=FUNCTION, source="records")
        result["findings"] = fresh[:_MAX_FINDINGS]
    except Exception:  # noqa: BLE001 - the change itself stands
        _log.exception("record change %s: follow-up failed", proposal.id)
        db.rollback()
        notes.append("The records were saved, but the file list couldn't be brought up to date.")
    proposal.result = result | {"notes": notes}
    db.commit()


def _message(plan: Plan, approver: User) -> str:
    return "\n".join([f"records: {plan.preview.summary}", "", *plan.preview.lines(),
                      f"Approved by {approver.display_name}"])


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(filestore.FILES_ROOT), "-c", "core.quotepath=off", *args],
                          capture_output=True, text=True, check=True).stdout


def _write(
    plan: Plan, message: str, author: User, notes: list[str],
) -> tuple[list[str], list[tuple[str, str]]]:
    """Folders, files, registers, and what's made from them (build files, the Excel
    copy), in one commit. Returns the record files written and the files moved (from, to)."""
    root = plan.after.root
    undo: list[Callable[[], object]] = []
    written: list[str] = []
    moved: list[tuple[str, str]] = []
    paths: list[str] = []

    def make_folder(path: Path) -> None:
        if not path.is_dir():
            make_folder(path.parent)
            path.mkdir()
            undo.append(path.rmdir)

    def put(rel: str, data: bytes) -> None:
        full = root / rel
        make_folder(full.parent)
        before = full.read_bytes() if full.exists() else None
        temp = full.with_name(f".{full.name}.new")
        undo.append(lambda: temp.unlink(missing_ok=True))
        temp.write_bytes(data)
        os.replace(temp, full)
        undo.append(lambda: full.unlink() if before is None else full.write_bytes(before))
        paths.append(rel)

    try:
        for f in plan.preview.files:
            if f.action == "create_folder":
                put(f"{f.path}/.gitkeep", b"")
                continue
            old, new = root / f.path, root / f.to
            make_folder(new.parent)
            if new.exists():
                raise FileExistsError(f"there's already a file at {f.to}")
            os.rename(old, new)
            undo.append(lambda old=old, new=new: os.rename(new, old))
            moved.append((f.path, f.to))
            paths.append(f.to)
        for register in plan.changed:
            rel = store.register_path(register)
            put(rel, store.as_csv(register, getattr(plan.after, register)).encode())
            written.append(rel)
        for what, make in (
            ("Excel copy of the registers", lambda: [(WORKBOOK, workbook(plan.after, date.today()))]),
            ("build files and shopping lists", lambda: list(build_files.outdated(plan.after, date.today()))),
        ):
            try:
                made = make()
            except Exception:  # noqa: BLE001 - for people to read; the registers don't need them
                _log.exception("couldn't make the %s", what)
                notes.append(f"The {what} couldn't be made this time.")
                continue
            for rel, data in made:
                put(rel, data)
                written.append(rel)
        if moved:  # git refuses to stage the removal of a file it never tracked
            paths += [p for p in _git("ls-files", "--", *(old for old, _ in moved)).splitlines() if p]
        filestore.git_commit(paths, message, author_name=author.display_name, author_email=author.email)
    except Exception:
        for step in reversed(undo):
            try:
                step()
            except OSError:
                _log.exception("couldn't undo part of a failed record change")
        subprocess.run(["git", "-C", str(filestore.FILES_ROOT), "reset", "-q"], capture_output=True)
        raise
    return written, moved


def for_agent(db: DbSession, conversation_id: uuid.UUID) -> list[dict]:
    """The latest changes one conversation asked for and what became of them, oldest
    first, for the agent to go on from."""
    latest = db.scalars(
        select(ProposalRecord)
        .where(ProposalRecord.conversation_id == conversation_id, ProposalRecord.kind == changes.KIND)
        .order_by(ProposalRecord.created_at.desc()).limit(8)
    ).all()
    out = []
    for p in reversed(latest):
        preview = p.change or {}
        status = "replaced by a later change" if p.error == _REPLACED else _STATUS_WORDS.get(p.status, p.status)
        entry = {"change_id": str(p.id), "status": status,
                 "summary": p.summary, "numbers_issued": preview.get("issued"), "why_it_failed": p.error if p.status == "failed" else None,
                 "found_afterwards": p.findings}
        if p.status == "pending":
            entry |= {"steps": p.payload["steps"], "preview": preview}
        out.append({k: v for k, v in entry.items() if v})
    return out


def replace_pending(db: DbSession, new: ProposalRecord) -> None:
    """A change prepared to take the place of an earlier one: withdraw that one. If it
    was decided in the meantime, the new one starts from the wrong place, so it's
    refused instead. Caller commits."""
    try:
        old = db.get(ProposalRecord, uuid.UUID(new.payload["replaces"]), with_for_update=True)
    except ValueError:
        old = None
    if old is None or old.conversation_id != new.conversation_id or old.kind != changes.KIND:
        problem = "it was meant to replace a change that isn't from this conversation"
    elif old.status != "pending":
        problem = f"the change it was meant to replace had already been {old.status}"
    else:
        old.status, old.decided_at = "rejected", datetime.now(timezone.utc)
        old.error = _REPLACED
        return
    new.status, new.decided_at = "failed", datetime.now(timezone.utc)
    new.error = f"Nothing was changed: {problem}. Ask the agent to prepare it again."


def timeline_nodes(container: Project, user: User, db: DbSession) -> list[dict]:
    """One marker per change made: all of them on Engineering, and on a project those
    asked for there."""
    if not can_see_function(user, FUNCTION):
        return []
    stmt = select(ProposalRecord).where(ProposalRecord.kind == changes.KIND, ProposalRecord.status == "executed")
    if container.kind != "function_stream":
        stmt = stmt.where(ProposalRecord.project_id == container.id)
    elif container.function != FUNCTION:
        return []
    return [
        {
            "id": f"change:{p.id}", "kind": "change", "type": "change", "name": p.summary,
            "time": int((p.decided_at or p.created_at).timestamp() * 1000),
            "desc": f"Engineering records · asked for by {p.requested_by}", "facet": "00_index",
        }
        for p in db.scalars(stmt)
    ]
