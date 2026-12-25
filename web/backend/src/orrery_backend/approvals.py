"""The approval queue: list pending proposals, approve (execute), reject.

An admin sees and decides everyone's. Others see their own, read-only.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from orrery_lib.records.changes import KIND as RECORD_CHANGE

from . import commit_path
from .agents import REGISTRY
from .auth import current_user
from .db import get_db
from .engineering import records
from .governance import execute_proposal
from .models import ProposalRecord, User
from .permissions import is_admin, require_admin
from .schemas import ProposalOut

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


def proposals_for(
    user: User, db: DbSession, *, status: str | None = None
) -> list[ProposalRecord]:
    """The proposals this user may see, newest first; optionally one status."""
    stmt = select(ProposalRecord)
    if not is_admin(user):
        stmt = stmt.where(ProposalRecord.user_id == user.id)
    if status is not None:
        stmt = stmt.where(ProposalRecord.status == status)
    return list(db.scalars(stmt.order_by(ProposalRecord.created_at.desc())))


@router.get("", response_model=list[ProposalOut])
def list_approvals(
    status_filter: str = Query("pending", alias="status"),
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
) -> list[ProposalRecord]:
    return proposals_for(user, db, status=None if status_filter == "all" else status_filter)


def _get_pending(db: DbSession, proposal_id: uuid.UUID) -> ProposalRecord:
    """Holds the row until this decision is saved, so nobody else can decide it too."""
    rec = db.get(ProposalRecord, proposal_id, with_for_update=True, populate_existing=True)
    if rec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "proposal not found")
    if rec.status != "pending":
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"proposal already {rec.status}"
        )
    return rec


@router.post("/{proposal_id}/approve", response_model=ProposalOut)
async def approve(
    proposal_id: uuid.UUID,
    user: User = Depends(require_admin),
    db: DbSession = Depends(get_db),
) -> ProposalRecord:
    # Off the event loop: it waits if someone else is deciding the same one.
    rec = await run_in_threadpool(_get_pending, db, proposal_id)
    rec.decided_by = user.id
    if rec.kind == RECORD_CHANGE:
        await run_in_threadpool(records.carry_out, db, rec, user)
    elif rec.kind in commit_path.FILE_OPS:
        # Human file mutations are performed by the backend, not the agent.
        try:
            commit_path.execute_file_op(db, rec.kind, rec.payload)
            rec.status = "executed"
            rec.error = None
        except Exception as exc:  # noqa: BLE001 - record failure on the row
            rec.status = "failed"
            rec.error = str(exc)
        rec.decided_at = datetime.now(timezone.utc)
    else:
        agent = REGISTRY.get(rec.agent_id)
        if agent is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "unknown agent")
        await execute_proposal(db, rec, agent.url)  # sets executed | failed
    db.commit()
    db.refresh(rec)
    return rec


@router.post("/{proposal_id}/reject", response_model=ProposalOut)
def reject(
    proposal_id: uuid.UUID,
    user: User = Depends(require_admin),
    db: DbSession = Depends(get_db),
) -> ProposalRecord:
    rec = _get_pending(db, proposal_id)
    rec.status = "rejected"
    rec.decided_by = user.id
    rec.decided_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(rec)
    return rec
