"""Risk classification + proposal execution.

The agent suggests a risk tag; the backend decides the FINAL routing and
may override it (CLAUDE.md: risk classification is honest — an
external-fetch-and-write is never low, whatever the agent claims).

Routing: low auto-executes; medium/high queue for an admin's approval. Only an
admin acts through an agent directly: for anyone else, low is raised to medium.
Execution delegates to the agent's bounded write path (`POST /execute`);
the backend is the only caller, only after routing.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import httpx
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session as DbSession

from orrery_lib.records.changes import KIND as RECORD_CHANGE
from orrery_lib.records.changes import risk_of

from . import commit_path, functions
from .models import ProposalRecord

_log = logging.getLogger("orrery.governance")

_ORDER = {"low": 0, "medium": 1, "high": 2}

# Minimum honest risk per action kind, overriding a too-low agent claim.
_RISK_FLOOR = {
    # Downloads from an arbitrary URL + writes to Drive — never "low".
    "save_spec": "medium",
    # Creating a new corporate draft document — a bounded write; queue it.
    "save_draft": "medium",
}


def classify(kind: str, agent_risk: str, *, for_admin: bool, payload: dict) -> str:
    """The final risk. `for_admin`: the agent was asked by an admin."""
    risk = agent_risk if agent_risk in _ORDER else "medium"
    floor = _RISK_FLOOR.get(kind, "low") if for_admin else "medium"
    if kind == RECORD_CHANGE:  # always approved, an admin's own included
        floor = risk_of(payload.get("steps") or [])
    return max(risk, floor, key=lambda r: _ORDER[r])


async def execute_proposal(
    db: DbSession, proposal: ProposalRecord, agent_url: str
) -> None:
    """Run an approved/auto proposal via the agent's /execute path and
    record the outcome on the row. Caller commits."""
    try:
        async with httpx.AsyncClient(timeout=300.0) as client:
            resp = await client.post(
                f"{agent_url}/execute",
                json={"kind": proposal.kind, "payload": proposal.payload},
            )
            resp.raise_for_status()
            data = resp.json()
        proposal.status = "executed"
        proposal.result = data.get("result")
        proposal.error = None
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text
        try:
            detail = exc.response.json().get("detail", detail)
        except Exception:
            pass
        proposal.status = "failed"
        proposal.error = detail
    except Exception as exc:
        proposal.status = "failed"
        proposal.error = str(exc)
    proposal.decided_at = datetime.now(timezone.utc)
    if proposal.status == "executed":
        await run_in_threadpool(_catalog_saved, db, proposal)


def _catalog_saved(db: DbSession, proposal: ProposalRecord) -> None:
    """List a file the agent saved, so it opens in the viewer and turns up in search."""
    result = proposal.result or {}
    path = result.get("path") or result.get("file_id")
    function = functions.function_for_agent(proposal.agent_id)
    if not path or not function or not path.startswith(f"{functions.FUNCTIONS[function].folder}/"):
        return
    db.commit()  # the outcome stands even if this fails
    try:
        commit_path.catalog_files(db, [path], function=function, source="agent")
    except Exception:  # noqa: BLE001
        _log.exception("couldn't catalog %s", path)
        db.rollback()
