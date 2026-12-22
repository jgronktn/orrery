"""Who can see and do what — the single place account roles are interpreted.

- admin   — everything, plus managing accounts.
- partner — sees everything (Corporate included); limited actions.
- member  — sees only the functions an admin granted (`user_functions`), and the
            projects under them. Corporate can never be granted to a member.

Visibility fails closed: an unknown role, or a function added later, shows a
member nothing until an admin grants it.
"""
from __future__ import annotations

from fastapi import Depends, HTTPException, status

from .auth import current_user
from .functions import ACTIVE_FUNCTIONS
from .models import Project, User

ROLES: tuple[str, ...] = ("admin", "partner", "member")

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


def require_admin(user: User = Depends(current_user)) -> User:
    """Dependency: the signed-in user, who must be an admin."""
    if not is_admin(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin only")
    return user
