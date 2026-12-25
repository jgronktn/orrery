"""ORM models.

This phase: users, server-side sessions, password-reset tokens. The user
record carries nullable MFA fields (schema-ready, not implemented) and a
role/status per CLAUDE.md. Projects, project memberships, tasks,
proposals, and Gmail tokens arrive in later steps.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import Uuid as SAUuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255))
    # admin | partner | member — interpreted only in permissions.py.
    role: Mapped[str] = mapped_column(String(50), default="member")
    status: Mapped[str] = mapped_column(String(20), default="active")

    # MFA (TOTP) — schema-ready per CLAUDE.md, not implemented this phase.
    mfa_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    sessions: Mapped[list["Session"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    function_grants: Mapped[list["UserFunction"]] = relationship(
        cascade="all, delete-orphan"
    )


class UserFunction(Base):
    """A function a `member` may see. Admins and partners see all of them, so
    they have no rows (see permissions.py)."""

    __tablename__ = "user_functions"
    __table_args__ = (UniqueConstraint("user_id", "function"),)

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    function: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Session(Base):
    """Server-side session. The signed cookie carries this row's id."""

    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="sessions")


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # sha256 of the raw token; the emailed link carries the raw token.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(220), unique=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A container is either a bounded, cross-functional `project` (explicit
    # membership + project_agents) or a perpetual `function_stream` (1:1 with
    # one function, implicit single agent, inherited function-access). Streams
    # are system-provisioned, so created_by is nullable.
    kind: Mapped[str] = mapped_column(
        String(20), default="project", server_default="project"
    )
    function: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    # Synthesis watermark (§5b): when this container's pending items were last
    # digested into knowledge. NULL until a future agent synthesis pass runs.
    last_synthesized_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    members: Mapped[list["ProjectMember"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    tasks: Mapped[list["Task"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


class ProjectMember(Base):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(20), default="member")  # owner | member
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    project: Mapped[Project] = relationship(back_populates="members")


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="todo")
    # task | milestone | reminder — controls how it reads on the timeline.
    kind: Mapped[str] = mapped_column(
        String(20), default="task", server_default="task"
    )
    # Sub-function facet (non-file activity). Set explicitly; defaults unset.
    facet: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # A free-text note / reference URL the user attaches on the timeline.
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Synthesis state (§5b) — see Catalog.synthesized.
    synthesized: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending"
    )
    # Id of this item's point in the `learnings` KB collection, so timeline
    # items are agent-searchable via search_kb. Set on create, re-synced on
    # edit, deleted with the item. NULL for un-indexed/legacy rows.
    kb_point_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # When it was marked done and by whom; cleared if reopened. NULL on items
    # finished before this was recorded. Set through activities.set_status.
    done_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    done_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    project: Mapped[Project] = relationship(back_populates="tasks")
    documents: Mapped[list["TaskDocument"]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )


class Conversation(Base):
    """One per (user, agent, project). project_id NULL = the global context."""

    __tablename__ = "conversations"
    __table_args__ = (UniqueConstraint("user_id", "agent_id", "project_id"),)

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    agent_id: Mapped[str] = mapped_column(String(50))
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.created_at",
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(20))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    # For assistant messages: the structured extras, so the UI re-renders on reload.
    artifacts: Mapped[list | None] = mapped_column(JSON, nullable=True)
    proposals: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class ProposalRecord(Base):
    """A proposed action awaiting (or past) governance routing.

    Risk-routed: low auto-executes (status starts `executed`); medium/high
    queue (`pending`) until an admin approves/rejects. `risk` here is the
    FINAL classification after any backend override of the agent's tag.
    """

    __tablename__ = "proposals"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=True, index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    agent_id: Mapped[str] = mapped_column(String(50))
    # Correlation id of the agent run that produced this proposal — joins the
    # DB approval outcome to the Logfire run span (tokens/cost). Nullable: rows
    # predate observability, and low-risk auto-exec still carries it.
    request_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(50))
    summary: Mapped[str] = mapped_column(Text)
    risk: Mapped[str] = mapped_column(String(10))  # low | medium | high
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", index=True
    )  # pending | rejected | executed | failed
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )

    user: Mapped[User] = relationship(foreign_keys=[user_id])

    @property
    def requested_by(self) -> str:
        """Whose request this came from, for the admin deciding on it."""
        return self.user.display_name

    @property
    def change(self) -> dict | None:
        """For a change to the engineering records: what it would do or, once made, did."""
        return (self.result or {}).get("preview") or self.payload.get("preview")

    @property
    def findings(self) -> list[str]:
        """What the check after a record change turned up, and anything left undone."""
        result = self.result or {}
        return [*result.get("notes", []), *result.get("findings", [])]


# ── Cross-functional projects: agents engaged + per-member-per-agent perms ──


class ProjectAgent(Base):
    """An agent engaged on a project (a project is cross-functional).
    Today every project has 'engineering'; future agents add rows here."""

    __tablename__ = "project_agents"
    __table_args__ = (UniqueConstraint("project_id", "agent_id"),)

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    agent_id: Mapped[str] = mapped_column(String(50))
    role: Mapped[str] = mapped_column(String(50), default="primary")  # free text
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    added_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )


class ProjectMemberAgent(Base):
    """Per-user, per-project, per-agent permissions. can_talk = may query
    this agent in this project; can_approve = may resolve its proposals."""

    __tablename__ = "project_member_agents"
    __table_args__ = (UniqueConstraint("project_id", "user_id", "agent_id"),)

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    agent_id: Mapped[str] = mapped_column(String(50))
    can_talk: Mapped[bool] = mapped_column(Boolean, default=True)
    can_approve: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class TaskDocument(Base):
    """A document reference attached to a task (link_task_to_doc)."""

    __tablename__ = "task_documents"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True
    )
    doc_path: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    task: Mapped["Task"] = relationship(back_populates="documents")


class Catalog(Base):
    """The universal file index. One row per file in the document store, by
    any ingress path (upload, timeline-drop, agent, email, scan). Cataloging
    is deterministic plumbing (Tier 0) — it makes a file findable the instant
    it exists, with no agent involved. `extracted_text` backs keyword search
    (a Postgres tsvector lives on this table); chunk embeddings live in the
    Qdrant `documents` collection. A file is a timeline *event* only when
    on_timeline is set (then occurred_at is its date)."""

    __tablename__ = "catalog"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    path: Mapped[str] = mapped_column(String(700), unique=True, index=True)  # rel to FILES_ROOT
    container_kind: Mapped[str] = mapped_column(String(20))  # project | function
    container_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    function: Mapped[str] = mapped_column(String(50))  # engineering, corporate, …
    sub_function: Mapped[str | None] = mapped_column(String(50), nullable=True)  # facet (later)
    type: Mapped[str] = mapped_column(String(20))  # node type: doc/code/email/…
    ext: Mapped[str | None] = mapped_column(String(20), nullable=True)
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(20))  # upload|timeline_drop|agent|email|scan
    uploader_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    on_timeline: Mapped[bool] = mapped_column(Boolean, default=False)
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A free-text note / reference URL the user attaches on the timeline.
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Synthesis state (§5b). Manual adds/edits default 'pending'; a future
    # batched agent pass digests them into `knowledge` facts and flips this to
    # 'synthesized'. Orthogonal to indexing — a 'pending' file is still
    # searchable. NOTE: knowledge facts written later carry a Qdrant payload
    # `source_activity_ids[]` linking back to the activity that produced them.
    synthesized: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ProjectDocumentLink(Base):
    """A reference link: a function-corpus file surfaced inside a project's
    folder tree as a shortcut, WITHOUT copying the file. `doc_path` is the
    source file (FILES_ROOT-relative, unique in `catalog`); `target_dir` is the
    project folder the shortcut appears in. One link per (project, doc_path)."""

    __tablename__ = "project_document_links"
    __table_args__ = (
        UniqueConstraint("project_id", "doc_path", name="uq_proj_doc_link"),
    )

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    doc_path: Mapped[str] = mapped_column(String(700))  # source file, rel to FILES_ROOT
    target_dir: Mapped[str] = mapped_column(String(700))  # project folder the shortcut shows in
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ProjectLinkFolder(Base):
    """A project folder designated as a "link folder" portal: a file dropped
    into `folder_path` is written into a function corpus
    (`dest_function`/`dest_dir`) instead of the project, and a
    ProjectDocumentLink shortcut is left behind. One portal per
    (project, folder_path)."""

    __tablename__ = "project_link_folders"
    __table_args__ = (
        UniqueConstraint("project_id", "folder_path", name="uq_proj_link_folder"),
    )

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    folder_path: Mapped[str] = mapped_column(String(700))  # project portal folder, rel to FILES_ROOT
    dest_function: Mapped[str] = mapped_column(String(50))  # registry key, e.g. "engr"
    dest_dir: Mapped[str] = mapped_column(String(700))  # function-corpus destination, rel to FILES_ROOT
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class VaultLogin(Base):
    """A per-user entry in the IT credential-account vault (the "Account Logins"
    surface). Metadata only — service, account/username, category, URL, notes,
    and whether MFA is on. NO passwords: those live in Bitwarden. Scoped to one
    user; each person sees only their own list, on any machine. Column names use
    safe (non-reserved) identifiers; the ORM attributes match the UI's fields."""

    __tablename__ = "vault_logins"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    svc: Mapped[str] = mapped_column(String(200))                            # service name
    user: Mapped[str] = mapped_column("username", String(320), default="")   # account / email
    cat: Mapped[str] = mapped_column(String(50), default="")                 # category
    url: Mapped[str] = mapped_column(String(1000), default="")
    desc: Mapped[str] = mapped_column("description", Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    mfa: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TransferItem(Base):
    """A per-user cross-device transfer item — the "Transfer" moon. Lets one
    person hand text (and later files) between their own browsers on different
    computers: device A creates an item, device B sees it (polling). Scoped to
    one user; nobody else's items are visible. `kind` is "text" for now; file
    columns arrive in the files step."""

    __tablename__ = "transfer_items"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(10), default="text", server_default="text")
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # File items (kind="file"): metadata + the bytes. `data` is deferred so the
    # list poll never loads blobs — only the download endpoint touches it.
    filename: Mapped[str | None] = mapped_column(String(500), nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(200), nullable=True)
    size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Shipment(Base):
    """An operations shipment record (the OPS agent's shipping domain): one
    package/consignment in (`inbound`) or out (`outbound`). Humans create and
    edit these through the UI form; the OPS agent only reads them. Its documents
    (packing slips, carrier receipts) live together in the store under
    `folder` and are linked via ShipmentDocument."""

    __tablename__ = "shipments"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    direction: Mapped[str] = mapped_column(String(10), index=True)  # inbound | outbound
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | in_transit | delivered | cancelled
    shipped_on: Mapped[date] = mapped_column(Date, index=True)
    received_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    carrier: Mapped[str] = mapped_column(String(100), default="")
    tracking_number: Mapped[str] = mapped_column(String(100), default="")
    counterparty: Mapped[str] = mapped_column(String(200), default="")
    contents: Mapped[str] = mapped_column(Text, default="")
    po_ref: Mapped[str] = mapped_column(String(100), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    # Optional link to a bounded project — the shipment then also shows on
    # that project's timeline.
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # The shipment's own folder in the store (FILES_ROOT-relative), fixed at
    # creation so later edits never scatter its documents.
    folder: Mapped[str] = mapped_column(String(500))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    documents: Mapped[list["ShipmentDocument"]] = relationship(
        back_populates="shipment", cascade="all, delete-orphan",
        order_by="ShipmentDocument.created_at",
    )


class ShipmentDocument(Base):
    """A document attached to a shipment (packing slip, receipt, …). The file
    itself is a cataloged store file; this row links its path to the shipment.
    Unlinking (or deleting the shipment) removes the link, never the file."""

    __tablename__ = "shipment_documents"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid, primary_key=True, default=uuid.uuid4)
    shipment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shipments.id", ondelete="CASCADE"), index=True
    )
    doc_path: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    shipment: Mapped["Shipment"] = relationship(back_populates="documents")
