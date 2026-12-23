"""Internal agent API: agent → backend, for the status lookup and the
project-scoped PM + research-log operations the agent can't do directly
(Postgres state, governed FS writes).

Auth: a short-lived signed **callback token** (minted by the backend for an
agent run) carried in the `X-Agent-Callback` header, encoding
`{user_id, agent_id, project_id or null}`. The backend validates it and enforces
`project_agents` — an agent not engaged on the project is refused. This keeps
the backend the single enforcement point; the agent never touches Postgres.

An agent can do no more here than the person it's working for could do in the UI:
their account is looked up on every call, so a role change applies at once.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from . import functions, projectstore
from .activities import index_task_kb, set_status
from .agent_scope import containers_in_view
from .db import get_db
from .history import build_status
from .models import Project, ProjectAgent, Task, TaskDocument, User
from .permissions import (
    EXECUTIVE_AGENT,
    can_see_project,
    can_use_agent,
    require_admin,
    require_can_modify,
)
from .schemas import (
    AgentTaskIn,
    AgentTaskUpdate,
    LinkDocIn,
    ResearchLogAppendIn,
    ResearchLogOut,
    TaskOut,
)
from .security import verify_agent_callback

router = APIRouter(prefix="/internal/agent", tags=["internal-agent"])


@dataclass
class AgentCaller:
    """Who an agent is working for, and where. No project = asked outside any
    function or project (the company map)."""

    user: User
    agent_id: str
    project: Project | None


@dataclass
class AgentContext(AgentCaller):
    project: Project


def agent_caller(request: Request, db: DbSession = Depends(get_db)) -> AgentCaller:
    token = request.headers.get("X-Agent-Callback", "")
    payload = verify_agent_callback(token) if token else None
    if not payload:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "invalid or missing agent callback token"
        )
    try:
        user_id = uuid.UUID(payload["user_id"])
        project_id = uuid.UUID(payload["project_id"]) if payload["project_id"] else None
        agent_id = str(payload["agent_id"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "malformed callback token")

    user = db.get(User, user_id)
    project = db.get(Project, project_id) if project_id else None
    if (
        user is None
        or user.status != "active"
        or (project_id is not None and (project is None or not can_see_project(user, project)))
        or not can_use_agent(user, agent_id, project)
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "unknown user or project")
    if project is None:
        return AgentCaller(user=user, agent_id=agent_id, project=None)

    # A function stream has one implicit agent (the function's). A project
    # engages agents explicitly via project_agents.
    if project.kind == "function_stream":
        engaged = functions.agent_for_function(project.function) == agent_id
    else:
        engaged = db.scalar(
            select(ProjectAgent).where(
                ProjectAgent.project_id == project.id,
                ProjectAgent.agent_id == agent_id,
            )
        ) is not None
    if not engaged:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"agent '{agent_id}' is not engaged on this container",
        )
    return AgentCaller(user=user, agent_id=agent_id, project=project)


def agent_context(caller: AgentCaller = Depends(agent_caller)) -> AgentContext:
    """An agent working inside a function or project."""
    if caller.project is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "this only works inside a function or project conversation",
        )
    return AgentContext(user=caller.user, agent_id=caller.agent_id, project=caller.project)


# ── Status + history ────────────────────────────────────────────────


@router.get("/status")
def status_and_history(
    project: str | None = None,
    since: date | None = None,
    until: date | None = None,
    caller: AgentCaller = Depends(agent_caller),
    db: DbSession = Depends(get_db),
) -> dict:
    """Where everything in view stands and how it got there, from everyone's
    work. `project` narrows it to the containers whose name matches."""
    found = containers_in_view(caller.user, caller.agent_id, caller.project, db)
    if project:
        wanted = project.strip().lower()
        matches = [c for c in found if wanted in (c.name.lower(), c.slug)] or [
            c for c in found if wanted in c.name.lower()
        ]
        if not matches:
            names = ", ".join(c.name for c in found)
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, f"no '{project}' here. In view: {names}"
            )
        found = matches
    # Shipments belong to Operations; another function's page leaves them out.
    in_project = caller.project is not None and caller.project.kind == "project"
    return build_status(
        found, caller.user, db, since=since, until=until,
        shipments=in_project or caller.agent_id in ("ops", EXECUTIVE_AGENT),
    )


# ── Tasks ───────────────────────────────────────────────────────────


@router.get("/tasks", response_model=list[TaskOut])
def list_project_tasks(
    ctx: AgentContext = Depends(agent_context), db: DbSession = Depends(get_db)
) -> list[Task]:
    return list(
        db.scalars(
            select(Task)
            .where(Task.project_id == ctx.project.id)
            .order_by(Task.created_at.desc())
        )
    )


@router.post("/tasks", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(
    body: AgentTaskIn,
    ctx: AgentContext = Depends(agent_context),
    db: DbSession = Depends(get_db),
) -> Task:
    task = Task(
        project_id=ctx.project.id,
        title=body.title,
        description=body.description,
        owner_id=body.owner_id,
        due_date=body.due_date,
        kind=body.kind,
        facet=body.facet,
        created_by=ctx.user.id,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    index_task_kb(task, ctx.project)  # → agent-searchable
    db.commit()
    return task


def _get_project_task(db: DbSession, ctx: AgentContext, task_id: uuid.UUID) -> Task:
    task = db.get(Task, task_id)
    if task is None or task.project_id != ctx.project.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "task not found in this project")
    return task


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def update_task(
    task_id: uuid.UUID,
    body: AgentTaskUpdate,
    ctx: AgentContext = Depends(agent_context),
    db: DbSession = Depends(get_db),
) -> Task:
    task = _get_project_task(db, ctx, task_id)
    require_can_modify(ctx.user, task.created_by)
    changed = False
    text_changed = False
    for field in ("title", "description", "status", "owner_id", "due_date", "kind", "facet"):
        value = getattr(body, field)
        if value is not None:
            if field == "status":
                set_status(task, value, ctx.user)
            else:
                setattr(task, field, value)
            changed = True
            if field in ("title", "description", "kind"):
                text_changed = True
    if changed:
        task.synthesized = "pending"  # edited → re-digest next synthesis pass
    if text_changed:
        index_task_kb(task, ctx.project)  # keep the KB in sync
    db.commit()
    db.refresh(task)
    return task


@router.post("/tasks/{task_id}/docs", response_model=TaskOut)
def link_task_to_doc(
    task_id: uuid.UUID,
    body: LinkDocIn,
    ctx: AgentContext = Depends(agent_context),
    db: DbSession = Depends(get_db),
) -> Task:
    require_admin(ctx.user)
    task = _get_project_task(db, ctx, task_id)
    db.add(TaskDocument(task_id=task.id, doc_path=body.doc_path))
    db.commit()
    db.refresh(task)
    return task


# ── Research log ────────────────────────────────────────────────────


def _container_rel_root(project: Project) -> str:
    """FILES_ROOT-relative folder for the container. A function stream resolves
    its folder via the registry (key ≠ folder); a project uses projects/<slug>."""
    if project.kind == "function_stream":
        fdef = functions.FUNCTIONS.get(project.function or "")
        return fdef.folder if fdef else (project.function or "")
    return f"projects/{project.slug}"


@router.get("/research-log", response_model=ResearchLogOut)
def read_research_log(
    ctx: AgentContext = Depends(agent_context),
) -> ResearchLogOut:
    content = projectstore.read_research_log(
        _container_rel_root(ctx.project), ctx.project.name
    )
    return ResearchLogOut(project_id=ctx.project.id, content=content)


@router.post("/research-log", response_model=ResearchLogOut)
def append_research_log(
    body: ResearchLogAppendIn,
    ctx: AgentContext = Depends(agent_context),
) -> ResearchLogOut:
    attribution = f"{ctx.agent_id} agent (for {ctx.user.display_name})"
    content = projectstore.append_research_log(
        _container_rel_root(ctx.project),
        ctx.project.name,
        body.section,
        body.content,
        attribution,
    )
    return ResearchLogOut(project_id=ctx.project.id, content=content)
