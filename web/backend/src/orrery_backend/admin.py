"""Account administration — admins only.

Invites return a set-password link for the admin to pass on (outbound email is
still console-only). The rules live in `accounts.py`, shared with its command
line.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session as DbSession

from . import accounts
from .config import settings
from .db import get_db
from .models import User
from .permissions import require_admin
from .schemas import AccountInviteIn, AccountInviteOut, AccountOut, AccountUpdateIn, PasswordLinkOut
from .security import NO_PASSWORD

router = APIRouter(
    prefix="/api/admin/users", tags=["admin"], dependencies=[Depends(require_admin)]
)


def _out(user: User) -> AccountOut:
    return AccountOut(
        id=user.id, email=user.email, display_name=user.display_name,
        role=user.role, status=user.status,
        functions=sorted(g.function for g in user.function_grants),
        pending=user.password_hash == NO_PASSWORD, created_at=user.created_at,
    )


def _get(user_id: uuid.UUID, db: DbSession) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "account not found")
    return user


def _refused(exc: accounts.AccountError) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, str(exc))


@router.get("", response_model=list[AccountOut])
def list_users(db: DbSession = Depends(get_db)) -> list[AccountOut]:
    return [_out(u) for u in accounts.list_accounts(db)]


@router.post("", response_model=AccountInviteOut, status_code=status.HTTP_201_CREATED)
def invite_user(body: AccountInviteIn, db: DbSession = Depends(get_db)) -> AccountInviteOut:
    try:
        user, link = accounts.invite(
            db, email=body.email, display_name=body.display_name,
            role=body.role, functions=body.functions,
        )
    except accounts.AccountError as exc:
        raise _refused(exc)
    return AccountInviteOut(
        user=_out(user), link=link, valid_days=settings.invite_ttl_days
    )


@router.patch("/{user_id}", response_model=AccountOut)
def update_user(
    user_id: uuid.UUID, body: AccountUpdateIn, db: DbSession = Depends(get_db)
) -> AccountOut:
    """Change role, a member's functions, or status (disable / enable)."""
    try:
        user = accounts.update(
            db, _get(user_id, db),
            role=body.role, functions=body.functions, status=body.status,
        )
    except accounts.AccountError as exc:
        raise _refused(exc)
    return _out(user)


@router.post("/{user_id}/link", response_model=PasswordLinkOut)
def reissue_link(user_id: uuid.UUID, db: DbSession = Depends(get_db)) -> PasswordLinkOut:
    """A new set-password link (invite expired, or a forgotten password)."""
    try:
        link = accounts.password_link(db, _get(user_id, db))
    except accounts.AccountError as exc:
        raise _refused(exc)
    return PasswordLinkOut(link=link, valid_days=settings.invite_ttl_days)
