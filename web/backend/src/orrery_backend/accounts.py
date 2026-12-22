"""Account management — invite, change role/functions, disable.

Shared by the admin API (`admin.py`) and this module's command line, which
exists to create the first admin and as a way back in without the UI:

    python -m orrery_backend.accounts list
    python -m orrery_backend.accounts invite EMAIL "NAME" ROLE [--functions engr,ops]
    python -m orrery_backend.accounts set-role EMAIL ROLE [--functions engr,ops]
    python -m orrery_backend.accounts disable|enable|link EMAIL
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable
from datetime import timedelta

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session as DbSession

from .auth import issue_password_link
from .config import settings
from .models import PasswordResetToken, Session, User, UserFunction
from .permissions import GRANTABLE_FUNCTIONS, ROLES
from .security import NO_PASSWORD


_EMAIL = TypeAdapter(EmailStr)


class AccountError(ValueError):
    """A refused account change; the message is safe to show the admin."""


def list_accounts(db: DbSession) -> list[User]:
    return list(db.scalars(select(User).order_by(User.created_at)))


def find_account(db: DbSession, email: str) -> User:
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        raise AccountError(f"no account for {email}")
    return user


def _check_role(role: str) -> None:
    if role not in ROLES:
        raise AccountError(f"unknown role '{role}' (use {', '.join(ROLES)})")


def _set_grants(user: User, wanted: Iterable[str]) -> None:
    """Make a member's function grants exactly `wanted`."""
    keys = set(wanted)
    refused = sorted(keys - set(GRANTABLE_FUNCTIONS))
    if refused:
        raise AccountError(
            f"can't grant {', '.join(refused)} to a member "
            f"(allowed: {', '.join(GRANTABLE_FUNCTIONS)})"
        )
    held = {g.function for g in user.function_grants}
    user.function_grants = [g for g in user.function_grants if g.function in keys]
    user.function_grants += [UserFunction(function=k) for k in sorted(keys - held)]


def _require_another_admin(db: DbSession, user: User) -> None:
    """Refuse a change that would leave no active admin. Locks the admin rows so
    two simultaneous demotions can't each count on the other."""
    others = db.scalars(
        select(User.id)
        .where(User.role == "admin", User.status == "active")
        .with_for_update()
    ).all()
    if not any(uid != user.id for uid in others):
        raise AccountError("this is the only active admin; make someone else admin first")


def password_link(db: DbSession, user: User) -> str:
    """A fresh set-password link for the admin to pass on; replaces older ones."""
    if user.status != "active":
        raise AccountError("account is disabled; enable it first")
    db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user.id))
    return issue_password_link(db, user, timedelta(days=settings.invite_ttl_days))


def invite(
    db: DbSession, *, email: str, display_name: str, role: str, functions: Iterable[str] = ()
) -> tuple[User, str]:
    """Create an account with no usable password, plus its set-password link."""
    _check_role(role)
    try:
        email = _EMAIL.validate_python(email.strip()).lower()
    except ValidationError:
        raise AccountError(f"'{email}' is not a valid email address") from None
    if db.scalar(select(func.count()).select_from(User).where(User.email == email)):
        raise AccountError("email already has an account")
    user = User(
        email=email, display_name=display_name.strip(), role=role,
        password_hash=NO_PASSWORD, status="active",
    )
    if role == "member":
        _set_grants(user, functions)
    db.add(user)
    db.commit()
    return user, password_link(db, user)


def update(
    db: DbSession,
    user: User,
    *,
    role: str | None = None,
    functions: Iterable[str] | None = None,
    status: str | None = None,
) -> User:
    """Change an account; omitted fields are left alone. Takes effect on the
    person's next request. Grants belong to members only, so leaving that role
    clears them."""
    if role is not None:
        _check_role(role)
    if status not in (None, "active", "disabled"):
        raise AccountError("status must be active or disabled")

    new_role = role or user.role
    new_status = status or user.status
    if (user.role, user.status) == ("admin", "active") and (
        (new_role, new_status) != ("admin", "active")
    ):
        _require_another_admin(db, user)

    if new_role != "member":
        user.function_grants = []
    elif functions is not None:
        _set_grants(user, functions)
    user.role, user.status = new_role, new_status
    if new_status == "disabled":
        # Sign them out everywhere and kill any unused link, so re-enabling the
        # account later doesn't quietly revive either.
        db.execute(delete(Session).where(Session.user_id == user.id))
        db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user.id))
    db.commit()
    return user


# ── Command line ────────────────────────────────────────────────────


def _describe(user: User) -> str:
    grants = ",".join(sorted(g.function for g in user.function_grants))
    if user.role != "member":
        grants = "(all)"
    waiting = "  [no password yet]" if user.password_hash == NO_PASSWORD else ""
    return (
        f"{user.email:<44} {user.role:<8} {user.status:<9} "
        f"{grants or '(none)':<22} {user.display_name}{waiting}"
    )


def _parse_functions(raw: str | None) -> list[str] | None:
    return None if raw is None else [p.strip() for p in raw.split(",") if p.strip()]


def main(argv: list[str] | None = None) -> int:
    from .db import SessionLocal

    ap = argparse.ArgumentParser(prog="python -m orrery_backend.accounts")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="show every account")
    grants_help = f"comma-separated, members only: {','.join(GRANTABLE_FUNCTIONS)}"
    p = sub.add_parser("invite", help="create an account and print its set-password link")
    p.add_argument("email")
    p.add_argument("name")
    p.add_argument("role", choices=ROLES)
    p.add_argument("--functions", help=grants_help)
    p = sub.add_parser("set-role", help="change role and/or a member's functions")
    p.add_argument("email")
    p.add_argument("role", choices=ROLES)
    p.add_argument("--functions", help=grants_help)
    for name, text in (
        ("disable", "block sign-in and end their sessions"),
        ("enable", "allow sign-in again"),
        ("link", "print a new set-password link"),
    ):
        sub.add_parser(name, help=text).add_argument("email")
    args = ap.parse_args(argv)

    with SessionLocal() as db:
        try:
            if args.cmd == "list":
                for u in list_accounts(db):
                    print(_describe(u))
                return 0
            if args.cmd == "invite":
                user, link = invite(
                    db, email=args.email, display_name=args.name, role=args.role,
                    functions=_parse_functions(args.functions) or (),
                )
                print(_describe(user))
                print(f"\nSet-password link (valid {settings.invite_ttl_days} days, one use):\n{link}")
                return 0
            user = find_account(db, args.email)
            if args.cmd == "link":
                print(password_link(db, user))
                return 0
            if args.cmd == "set-role":
                update(db, user, role=args.role, functions=_parse_functions(args.functions))
            else:
                update(db, user, status="disabled" if args.cmd == "disable" else "active")
            print(_describe(user))
            return 0
        except AccountError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
