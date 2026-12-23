"""What an agent run may read, given who is asking, which agent, and from where.

An agent never reaches past the person it's working for, and (the executive
assistant aside) never past its own function: Engineering answers from
Engineering, whoever asks. Within that, everything everyone added is in reach, so
the next person can pick up where the last one left off.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from orrery_lib.schema import AgentScope

from . import functions
from .models import Catalog, Project, ProjectDocumentLink, Shipment, User
from .permissions import EXECUTIVE_AGENT, can_see_function, can_see_project, visible_functions
from .projects import _container_rel_root


def _projects_of(function_keys: set[str], db: DbSession) -> list[Project]:
    return list(
        db.scalars(
            select(Project)
            .where(
                Project.kind == "project",
                Project.archived.is_(False),
                Project.function.in_(function_keys),
            )
            .order_by(Project.name)
        )
    )


def _streams_of(function_keys: set[str], db: DbSession) -> list[Project]:
    return list(
        db.scalars(
            select(Project)
            .where(Project.kind == "function_stream", Project.function.in_(function_keys))
            .order_by(Project.name)
        )
    )


def containers_in_view(
    user: User, agent_id: str, container: Project | None, db: DbSession
) -> list[Project]:
    """What a status question covers: in a project, that project; on a function's
    page, the function and all its projects; for the executive assistant outside a
    project, the whole company."""
    if container is not None and container.kind == "project":
        return [container]
    if agent_id == EXECUTIVE_AGENT:
        keys = visible_functions(user)
    else:
        key = container.function if container else functions.function_for_agent(agent_id)
        keys = {key} & visible_functions(user) if key else set()
    found = _streams_of(keys, db) + _projects_of(keys, db)
    return [c for c in found if can_see_project(user, c)]


def visible_links(project: Project, user: User, db: DbSession) -> list[dict]:
    """Files linked into a project from a function's corpus, leaving out stale
    links and files this user can't see."""
    rows = db.execute(
        select(ProjectDocumentLink.doc_path, ProjectDocumentLink.target_dir, Catalog.function)
        .join(Catalog, Catalog.path == ProjectDocumentLink.doc_path)
        .where(ProjectDocumentLink.project_id == project.id)
    ).all()
    return [
        {
            "path": r.doc_path,
            "name": r.doc_path.rsplit("/", 1)[-1],
            # The project folder the link appears in (so the agent's
            # list_directory can show it there).
            "target_dir": r.target_dir,
            "function": r.function,
        }
        for r in rows
        if can_see_function(user, r.function)
    ]


def scope_for(
    user: User,
    agent_id: str,
    container: Project | None,
    links: list[dict],
    db: DbSession,
) -> AgentScope:
    if agent_id == EXECUTIVE_AGENT:  # can_use_agent lets in only those who see all
        return AgentScope(everything=True)

    own = functions.function_for_agent(agent_id)
    base = {own, container.function if container else None} & visible_functions(user)
    folder_of = {c.id: _container_rel_root(c) for c in _projects_of(base, db)}
    corpora = [functions.FUNCTIONS[k].folder for k in sorted(base)]

    # Material from another function that this project pulls in widens what the
    # run may draw on, and so who may see the facts it saves.
    pulled_in = {link["function"] for link in links}
    if container is not None and container.kind == "project":
        if can_see_function(user, "ops") and db.scalar(
            select(Shipment.id).where(Shipment.project_id == container.id).limit(1)
        ):
            pulled_in.add("ops")
        here = _container_rel_root(container)
        siblings = [f for cid, f in folder_of.items() if cid != container.id]
        folders = [here, *(c for c in corpora if c != here)]
        return AgentScope(
            functions=sorted(base | pulled_in), folders=folders, also_readable=siblings
        )
    here = _container_rel_root(container) if container else None
    folders = sorted(corpora, key=lambda c: c != here) + list(folder_of.values())
    return AgentScope(functions=sorted(base), folders=folders)
