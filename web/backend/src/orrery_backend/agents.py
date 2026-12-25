"""Agent registry + the route that proxies a query to an agent service.

The backend is the ONLY caller of agent HTTP services (CLAUDE.md
invariant). The registry is data-driven so future agents (bookkeeping,
EA, …) are added here without new routing code; only engineering is
wired up now.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from orrery_lib.records.changes import KIND as RECORD_CHANGE
from orrery_lib.schema import (
    AgentCallback,
    AgentRequest,
    AgentResponse,
    ConversationTurn,
    Risk,
)

from .agent_scope import scope_for, visible_links
from .auth import current_user
from .config import settings
from .db import get_db
from .engineering import records
from .governance import classify, execute_proposal
from .models import (
    Conversation,
    Message,
    Project,
    ProposalRecord,
    Task,
    User,
)
from .permissions import can_use_agent, is_admin, require_admin
from .projects import _container_rel_root, get_container
from .schemas import AgentSummary, MessageOut, SendMessageIn
from .security import sign_agent_callback
from .slack import notify_approval


@dataclass(frozen=True)
class AgentDescriptor:
    id: str
    name: str
    description: str
    url: str


REGISTRY: dict[str, AgentDescriptor] = {
    "engineering": AgentDescriptor(
        id="engineering",
        name="Engineering",
        description="Drive document Q&A, parts/vendor research, and template drafting.",
        url=settings.engineering_agent_url,
    ),
    "corporate": AgentDescriptor(
        id="corporate",
        name="Executive Assistant",
        description="Cross-function reach: reads across every function + project, "
        "synthesizes, and drafts corporate documents.",
        url=settings.corporate_agent_url,
    ),
    "ops": AgentDescriptor(
        id="ops",
        name="Operations",
        description="Operations records Q&A — shipments in/out and their "
        "packing slips + receipts — and ops drafting.",
        url=settings.ops_agent_url,
    ),
}

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.get("", response_model=list[AgentSummary])
def list_agents(user: User = Depends(current_user)) -> list[AgentSummary]:
    return [
        AgentSummary(id=a.id, name=a.name, description=a.description)
        for a in REGISTRY.values()
    ]


@router.post("/{agent_id}/run", response_model=AgentResponse)
async def run_agent(
    agent_id: str, req: AgentRequest, _: User = Depends(require_admin)
) -> AgentResponse:
    """Send an agent a raw request, for testing. Admin only: the caller writes
    the request's scope, so it could ask for anything."""
    agent = _require_agent(agent_id)
    try:
        async with httpx.AsyncClient(timeout=300.0) as client:
            resp = await client.post(f"{agent.url}/run", json=req.model_dump())
            resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"agent '{agent_id}' error: {exc}"
        )
    return AgentResponse.model_validate(resp.json())


# ── Persisted, project-scoped conversation ──────────────────────────
# Conversation state lives in Postgres (the agent stays stateless): one
# conversation per (user, agent, project); project_id=None is the company-wide
# context (the executive assistant). Conversations are private to the user: the
# next person picks up from what was recorded (history.py), not from the chat.


def _require_agent(agent_id: str) -> AgentDescriptor:
    agent = REGISTRY.get(agent_id)
    if agent is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown agent")
    return agent


def _require_access(user: User, agent_id: str, container: Project | None) -> None:
    if not can_use_agent(user, agent_id, container):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "you don't have access to this agent"
        )


def _recent_activities(project: Project, db: DbSession, limit: int = 50) -> list[dict]:
    """The project's newest timeline items, with who did what and when."""
    tasks = db.scalars(
        select(Task)
        .where(Task.project_id == project.id)
        .order_by(Task.created_at.desc())
        .limit(limit)
    ).all()
    names = dict(db.execute(select(User.id, User.display_name)).all())
    return [
        {
            "kind": t.kind,
            "title": t.title,
            "description": t.description,
            "note": t.note,
            "status": t.status,
            "due_date": t.due_date.isoformat() if t.due_date else None,
            "added_by": names.get(t.created_by),
            "added_on": t.created_at.date().isoformat(),
            "done_by": names.get(t.done_by),
            "done_on": t.done_at.date().isoformat() if t.done_at else None,
        }
        for t in tasks
    ]


def _find_conversation(
    db: DbSession, user: User, agent_id: str, project_id: uuid.UUID | None
) -> Conversation | None:
    stmt = select(Conversation).where(
        Conversation.user_id == user.id, Conversation.agent_id == agent_id
    )
    stmt = (
        stmt.where(Conversation.project_id.is_(None))
        if project_id is None
        else stmt.where(Conversation.project_id == project_id)
    )
    return db.scalar(stmt)


@router.get("/{agent_id}/messages", response_model=list[MessageOut])
def get_messages(
    agent_id: str,
    project_id: uuid.UUID | None = None,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
) -> list[Message]:
    _require_agent(agent_id)
    container = get_container(project_id, user, db) if project_id is not None else None
    _require_access(user, agent_id, container)
    conv = _find_conversation(db, user, agent_id, project_id)
    return list(conv.messages) if conv else []


@router.post("/{agent_id}/messages", response_model=list[MessageOut])
async def send_message(
    agent_id: str,
    body: SendMessageIn,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
) -> Message:
    agent = _require_agent(agent_id)
    # Correlation id for this run: tagged on the agent-run span and stored on
    # any proposal it produces, so spend can be sliced by governance outcome.
    request_id = str(uuid.uuid4())

    container: Project | None = None
    links: list[dict] = []
    project_context: dict | None = None
    if body.project_id is not None:
        container = get_container(body.project_id, user, db)
    _require_access(user, agent_id, container)
    if container is not None:
        project_context = {
            "project_id": str(container.id),
            "project_name": container.name,
            "folder": _container_rel_root(container),
        }
        if container.kind == "project":
            # Files linked in from a function's corpus: give the agent their real
            # paths so it treats them as project context and can read them.
            links = visible_links(container, user, db)
            if links:
                project_context["linked_files"] = links
            # Timeline items (notes / decisions / action items / reminders /
            # milestones) on this project — so the agent answers about the
            # project's notes/decisions from these, not the research log or files.
            activities = _recent_activities(container, db)
            if activities:
                project_context["activities"] = activities
    # A short-lived callback token, so the agent can look up status and (inside a
    # function or project) work with its items and research log.
    callback = AgentCallback(
        token=sign_agent_callback(
            {
                "user_id": str(user.id),
                "agent_id": agent_id,
                "project_id": str(container.id) if container else None,
            }
        ),
        backend_url=settings.backend_internal_url,
    )

    conv = _find_conversation(db, user, agent_id, body.project_id)
    if conv is None:
        conv = Conversation(
            user_id=user.id, agent_id=agent_id, project_id=body.project_id
        )
        db.add(conv)
        db.flush()

    if earlier := records.for_agent(db, conv.id):
        project_context = (project_context or {}) | {"record_changes": earlier}

    history = [
        ConversationTurn(role=m.role, content=m.content) for m in conv.messages
    ]
    req = AgentRequest(
        query=body.query,
        conversation_history=history,
        project_context=project_context,
        scope=scope_for(user, agent_id, container, links, db),
        callback=callback,
        request_id=request_id,
    )
    # End the transaction before the (possibly minutes-long) wait. Held open, a
    # new conversation's row stays locked, and a second message from the same
    # person would block the event loop, and with it the whole backend, for good.
    db.commit()
    try:
        async with httpx.AsyncClient(timeout=300.0) as client:
            resp = await client.post(f"{agent.url}/run", json=req.model_dump())
            resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"agent '{agent_id}' error: {exc}"
        )
    answer = AgentResponse.model_validate(resp.json())

    # Route each proposal: low auto-executes (admins only); the rest queue for an
    # admin's approval (with a Slack heads-up). The honest, possibly-overridden
    # risk is reflected back into the stored message so the UI and queue agree.
    for p in answer.proposals:
        final = classify(p.kind, p.risk.value, for_admin=is_admin(user), payload=p.payload)
        p.risk = Risk(final)
        record = ProposalRecord(
            user_id=user.id,
            conversation_id=conv.id,
            project_id=body.project_id,
            agent_id=agent_id,
            kind=p.kind,
            summary=p.summary,
            risk=final,
            payload=p.payload,
            status="pending",
            request_id=request_id,
        )
        db.add(record)
        db.flush()
        if p.kind == RECORD_CHANGE and p.payload.get("replaces"):
            await run_in_threadpool(records.replace_pending, db, record)
        if record.status != "pending":
            continue
        if final == "low":
            record.decided_by = user.id
            await execute_proposal(db, record, agent.url)
        else:
            notify_approval(p.summary, final)

    user_msg = Message(conversation_id=conv.id, role="user", content=body.query)
    db.add(user_msg)
    assistant = Message(
        conversation_id=conv.id,
        role="assistant",
        content=answer.text,
        artifacts=[a.model_dump() for a in answer.artifacts],
        proposals=[p.model_dump() for p in answer.proposals],
    )
    db.add(assistant)
    db.commit()
    db.refresh(user_msg)
    db.refresh(assistant)
    # Return both persisted turns (with real ids) so the UI can address each
    # message — e.g. to delete one and prune it from future context.
    return [user_msg, assistant]


@router.delete(
    "/{agent_id}/messages/{message_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_message(
    agent_id: str,
    message_id: uuid.UUID,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
) -> None:
    """Delete one message from the user's conversation. Since conversation
    history is what the agent sees, this prunes that turn from future context."""
    _require_agent(agent_id)
    msg = db.get(Message, message_id)
    if msg is not None:
        conv = db.get(Conversation, msg.conversation_id)
        if conv is not None and conv.user_id == user.id and conv.agent_id == agent_id:
            db.delete(msg)
            db.commit()
            return None
    raise HTTPException(status.HTTP_404_NOT_FOUND, "message not found")
