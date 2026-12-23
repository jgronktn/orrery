"""Who can see and do what — the single place account roles are interpreted.

- admin   — everything, plus managing accounts.
- partner — sees everything (Corporate included); adds only.
- member  — sees only the functions an admin granted (`user_functions`), and the
            projects under them. Corporate can never be granted to a member.
            Adds only.

"Adds only": can add timeline items, upload files, and log shipments, and can
change or delete the timeline items and shipments they added themselves. Existing
files, folders, projects and links are the admin's to change, and an agent's
proposal always waits for an admin. A route that changes or removes something must
depend on `require_admin` or call `require_can_modify`.

Visibility fails closed: an unknown role, or a function added later, shows a
member nothing until an admin grants it.
"""
from __future__ import annotations

import uuid

from fastapi import Depends, HTTPException, status

from .auth import current_user
from .functions import ACTIVE_FUNCTIONS, FALLBACK_AGENT, agent_for_function, function_for_agent
from .models import Project, User

ROLES: tuple[str, ...] = ("admin", "partner", "member")

# The one agent that reads across every function.
EXECUTIVE_AGENT = "corporate"

# What an admin may grant a member. Corporate is admin/partner only.
GRANTABLE_FUNCTIONS: tuple[str, ...] = tuple(k for k in ACTIVE_FUNCTIONS if k != "corp")


def is_admin(user: User) -> bool:
    return user.role == "admin"


def sees_everything(user: User) -> bool:
    return user.role in ("admin", "partner")


def visible_functions(user: User) -> set[str]:
    """The functions whose streams, projects, and files this user can see."""
    if sees_everything(user):
        return set(ACTIVE_FUNCTIONS)
    return {g.function for g in user.function_grants} & set(GRANTABLE_FUNCTIONS)


def can_see_function(user: User, function: str | None) -> bool:
    return function in visible_functions(user)


def can_see_project(user: User, project: Project) -> bool:
    """A project is visible to everyone who can see its function."""
    return sees_everything(user) or can_see_function(user, project.function)


def can_use_agent(user: User, agent_id: str, container: Project | None = None) -> bool:
    """An agent is open to whoever can see its function, so the executive
    assistant (Corporate's agent) is admin/partner only. In a project whose
    function has no agent, the fallback agent answers for anyone who can see the
    project; what it may read is still limited to them (agent_scope)."""
    if sees_everything(user):
        return True
    if can_see_function(user, function_for_agent(agent_id)):
        return True
    return (
        agent_id == FALLBACK_AGENT
        and container is not None
        and container.kind == "project"
        and agent_for_function(container.function) is None
        and can_see_project(user, container)
    )


def require_admin(user: User = Depends(current_user)) -> User:
    """Dependency: the signed-in user, who must be an admin."""
    if not is_admin(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only an admin can do that")
    return user


def can_modify(user: User, created_by: uuid.UUID | None) -> bool:
    """Change or delete an item: an admin any item, everyone else their own."""
    return is_admin(user) or created_by == user.id


def require_can_modify(user: User, created_by: uuid.UUID | None) -> None:
    if not can_modify(user, created_by):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "you can only change items you added yourself"
        )
