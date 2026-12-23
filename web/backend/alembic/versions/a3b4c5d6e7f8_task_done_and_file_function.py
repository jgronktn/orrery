"""record who finished an item and when; label project files with their function

Revision ID: a3b4c5d6e7f8
Revises: f2a3b4c5d6e7
Create Date: 2026-12-22

`tasks.done_at` / `tasks.done_by` give the status history something to show.
Items already done keep NULL: nobody recorded when that happened.

Files uploaded to a project were always cataloged as Engineering's, whatever the
project's function. That label now decides whose searches find a file, so correct
it from the project. (The search index holds a copy; the backend corrects that at
startup — see labels.py.)
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3b4c5d6e7f8"
down_revision: str | None = "f2a3b4c5d6e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("done_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tasks", sa.Column("done_by", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_tasks_done_by_users", "tasks", "users", ["done_by"], ["id"], ondelete="SET NULL"
    )
    op.execute(
        "UPDATE catalog SET function = projects.function FROM projects "
        "WHERE catalog.container_kind = 'project' AND catalog.container_id = projects.id "
        "AND projects.function IS NOT NULL AND catalog.function <> projects.function"
    )


def downgrade() -> None:
    # The corrected catalog labels stay: the old ones were wrong.
    op.drop_constraint("fk_tasks_done_by_users", "tasks", type_="foreignkey")
    op.drop_column("tasks", "done_by")
    op.drop_column("tasks", "done_at")
