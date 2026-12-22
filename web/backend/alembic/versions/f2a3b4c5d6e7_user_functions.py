"""account roles: per-member function grants

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-12-22

`users.role` starts being enforced (admin | partner | member), and
`user_functions` lists the functions each member may see.

Every existing account is set to member with no functions, so nobody is promoted
by a migration: sign-up was open until now, so accounts may exist that nobody
vetted. The owner is made admin afterwards from the command line:
`python -m orrery_backend.accounts set-role <email> admin`.
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f2a3b4c5d6e7"
down_revision: str | None = "e1f2a3b4c5d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_functions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("function", sa.String(length=50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "function"),
    )
    op.create_index("ix_user_functions_user_id", "user_functions", ["user_id"])
    op.execute("UPDATE users SET role = 'member'")


def downgrade() -> None:
    op.drop_index("ix_user_functions_user_id", table_name="user_functions")
    op.drop_table("user_functions")
