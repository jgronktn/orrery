"""Pydantic request/response models for the backend's own API.

(The agent contract — AgentRequest/AgentResponse — is imported from
orrery_lib.schema, defined once and shared.)
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from orrery_lib.records.changes import ChangePreview
from orrery_lib.schema import Artifact, Proposal


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=256)
    display_name: str = Field(min_length=1, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    display_name: str
    role: str
    status: str
    created_at: datetime


class PasswordResetRequestIn(BaseModel):
    email: EmailStr


class PasswordResetConfirmIn(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=256)


class AuthConfigOut(BaseModel):
    allow_registration: bool


# ── Accounts (admin only) ───────────────────────────────────────────

Role = Literal["admin", "partner", "member"]


class AccountOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    role: str
    status: str
    functions: list[str]  # a member's granted functions; empty for admin/partner
    pending: bool  # invited, no password set yet
    created_at: datetime


class AccountInviteIn(BaseModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=200)
    role: Role
    functions: list[str] = []


class AccountInviteOut(BaseModel):
    user: AccountOut
    link: str  # one-use set-password link for the admin to pass on
    valid_days: int


class AccountUpdateIn(BaseModel):
    role: Role | None = None
    functions: list[str] | None = None
    status: Literal["active", "disabled"] | None = None


class PasswordLinkOut(BaseModel):
    link: str
    valid_days: int


class AgentSummary(BaseModel):
    id: str
    name: str
    description: str


# ── Projects ────────────────────────────────────────────────────────


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    function: str | None = None  # the function this project belongs to (e.g. "engr")


class ProjectUpdate(BaseModel):
    # Editable project details. The slug/folder is deliberately immutable — only
    # the human-facing label and description change. Fields left unset are
    # untouched; an empty `description` clears it.
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    description: str | None
    archived: bool
    created_at: datetime
    kind: str = "project"  # project | function_stream
    function: str | None = None  # set for function_stream
    role: str = "member"  # the requesting user's role in this project


# ── Tasks (minimal; schema ready for the future PM agent) ───────────


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = None
    due_date: date | None = None
    kind: str = "task"  # task | milestone | reminder
    facet: str | None = None


class TaskUpdate(BaseModel):
    # Completion toggle for actionable items (action item / milestone / reminder).
    status: Literal["todo", "done"]


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    description: str | None = None
    status: str
    kind: str = "task"
    facet: str | None = None
    owner_id: uuid.UUID | None = None
    due_date: date | None = None
    created_at: datetime


# ── Internal agent API (agent → backend, callback-token auth) ───────


class AgentTaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = None
    owner_id: uuid.UUID | None = None
    due_date: date | None = None
    kind: str = "task"  # task | milestone | reminder
    facet: str | None = None


class AgentTaskUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    status: str | None = None
    owner_id: uuid.UUID | None = None
    due_date: date | None = None
    kind: str | None = None
    facet: str | None = None


class LinkDocIn(BaseModel):
    doc_path: str = Field(min_length=1, max_length=500)


class ResearchLogAppendIn(BaseModel):
    section: str = Field(min_length=1)
    content: str = Field(min_length=1)


class ResearchLogOut(BaseModel):
    project_id: uuid.UUID
    content: str


# ── Project timeline ────────────────────────────────────────────────


class FileRenameIn(BaseModel):
    path: str
    new_name: str = Field(min_length=1, max_length=300)


class FileMoveIn(BaseModel):
    path: str
    target_dir: str = ""  # a facet folder within the container ("" = root)


class FileOpResult(BaseModel):
    status: str  # done | queued
    proposal_id: uuid.UUID | None = None


class SheetOut(BaseModel):
    """One sheet of a spreadsheet, or a CSV file, as text for the viewer."""

    name: str  # blank for a CSV
    rows: list[list[str]]  # all the same length
    more: bool  # there are rows after these


class FolderCreateIn(BaseModel):
    parent: str = ""  # folder path within the function ("" = function root)
    name: str = Field(min_length=1, max_length=120)


class TaskDocOut(BaseModel):
    id: uuid.UUID
    path: str  # FILES_ROOT-relative
    name: str
    type: str


class ContainerFile(BaseModel):
    path: str
    name: str
    type: str


class TaskDocLinkIn(BaseModel):
    path: str


class ProjectDocLinkIn(BaseModel):
    path: str  # source function-corpus file, FILES_ROOT-relative
    target_dir: str | None = None  # project folder the shortcut shows in (default: root)


class ProjectDocLinkOut(BaseModel):
    id: uuid.UUID
    path: str  # source file, FILES_ROOT-relative
    name: str
    type: str
    function: str  # registry key of the source corpus
    target_dir: str


class LinkFolderIn(BaseModel):
    folder_path: str  # project portal folder, FILES_ROOT-relative
    dest_function: str  # registry key, e.g. "engr"
    dest_dir: str  # function-corpus destination, FILES_ROOT-relative


class LinkFolderOut(BaseModel):
    id: uuid.UUID
    folder_path: str
    dest_function: str
    dest_dir: str


class SearchHit(BaseModel):
    id: uuid.UUID
    path: str
    title: str
    type: str
    snippet: str | None = None
    score: float | None = None
    mode: str  # keyword | semantic


class FunctionOut(BaseModel):
    key: str
    name: str
    folder: str
    agent: str | None  # the occupying agent's id, or null
    facets: list[str]
    stream_id: uuid.UUID  # the function_stream project row (for project-scoped routes)
    file_count: int
    reminder_count: int
    pending_count: int  # items added since last knowledge synthesis


class CompanyOut(BaseModel):
    name: str
    tagline: str


class FsTreeNode(BaseModel):
    """A node in a container's filesystem tree. Folders carry `children`
    (possibly empty); files have it as null."""

    name: str
    children: "list[FsTreeNode] | None" = None
    store_path: str | None = None  # FILES_ROOT-relative path (files only)
    # Linking (spec references): a leaf with `link_id` is a shortcut to a
    # function-corpus file (store_path is the SOURCE path); a folder with
    # `link_folder` is a portal whose drops route to `link_dest`.
    link_id: str | None = None
    link_folder: bool = False
    link_dest: str | None = None  # "function-folder" the portal routes to


class TimelineNode(BaseModel):
    id: str
    kind: str  # file | task
    name: str
    time: int  # ms epoch
    type: str  # code | style | markup | data | doc | image | other | task
    ext: str | None = None
    path: str | None = None
    size: int | None = None
    desc: str | None = None
    batch: str | None = None
    attached: bool = False
    status: str | None = None
    facet: str | None = None
    note: str | None = None
    direction: str | None = None  # email: "out" (sent) | "in" (received)
    function: str | None = None  # owning function key — set on the company union timeline
    can_edit: bool = False  # may the person asking change or remove it


class TimelineNoteIn(BaseModel):
    node_id: str  # task:<id> | doc:<id> | file:<path>
    note: str | None = None


class TimelineDateIn(BaseModel):
    node_id: str  # task:<id> (due_date) | doc:<id> (occurred_at)
    date: str  # YYYY-MM-DD (placed at noon UTC)


# ── Conversation (persisted, keyed on user+agent+project) ───────────


class SendMessageIn(BaseModel):
    query: str = Field(min_length=1)
    project_id: uuid.UUID | None = None  # None = global context


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: str
    content: str
    artifacts: list[Artifact] | None = None
    proposals: list[Proposal] | None = None
    created_at: datetime


# ── Approval queue ──────────────────────────────────────────────────


class ProposalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    agent_id: str
    kind: str
    summary: str
    risk: str
    status: str
    payload: dict
    result: dict | None = None
    error: str | None = None
    project_id: uuid.UUID | None = None
    requested_by: str  # display name of the person the agent was working for
    created_at: datetime
    decided_at: datetime | None = None
    change: ChangePreview | None = None  # a change to the engineering records, row by row
    findings: list[str] = []  # what checking the records afterwards turned up


class HomeOut(BaseModel):
    """Company Home read model — one round trip for the whole-company view."""

    company: CompanyOut
    functions: list[FunctionOut]
    timeline: list[TimelineNode]  # union, most-recent-first
    approvals: list[ProposalOut]  # pending: everyone's for an admin, else your own


# ── Credential-account vault (per-user "Account Logins") ─────────────
# Metadata only — never passwords (those live in Bitwarden).


class VaultLoginIn(BaseModel):
    svc: str = Field(min_length=1, max_length=200)  # service name (required)
    user: str = Field(default="", max_length=320)   # account / email
    cat: str = Field(default="", max_length=50)      # category
    url: str = Field(default="", max_length=1000)
    desc: str = ""                                    # description
    note: str = ""
    mfa: bool = False


class VaultLoginOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    svc: str
    user: str
    cat: str
    url: str
    desc: str
    note: str
    mfa: bool
    created_at: datetime


# ── Cross-device transfer ("Transfer" moon) — per-user, text for now ─


class TransferTextIn(BaseModel):
    text: str = Field(min_length=1, max_length=100_000)


class TransferItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    text: str | None = None
    filename: str | None = None
    content_type: str | None = None
    size: int | None = None
    created_at: datetime


# ── Operations: shipments (OPS shipping domain) ─────────────────────


class ShipmentIn(BaseModel):
    direction: Literal["inbound", "outbound"]
    status: Literal["pending", "in_transit", "delivered", "cancelled"] = "pending"
    shipped_on: date
    received_on: date | None = None
    carrier: str = Field(default="", max_length=100)
    tracking_number: str = Field(default="", max_length=100)
    counterparty: str = Field(default="", max_length=200)  # who it went to / came from
    contents: str = ""
    po_ref: str = Field(default="", max_length=100)  # PO / order number
    notes: str = ""
    project_id: uuid.UUID | None = None


class ShipmentDocOut(BaseModel):
    path: str  # FILES_ROOT-relative; open via /api/files/raw?path=
    name: str


class ShipmentOut(BaseModel):
    id: uuid.UUID
    direction: str
    status: str
    shipped_on: date
    received_on: date | None = None
    carrier: str
    tracking_number: str
    tracking_url: str | None = None  # carrier's own tracking page, if known
    counterparty: str
    contents: str
    po_ref: str
    notes: str
    project_id: uuid.UUID | None = None
    project_name: str | None = None
    folder: str
    documents: list[ShipmentDocOut] = []
    can_edit: bool = False  # may the person asking change or delete it
    created_at: datetime
    updated_at: datetime


# ── Engineering records (the Parts section) ──────────────────────────


class PartOut(BaseModel):
    """A row of the parts master, plus the assemblies that use it."""

    part_number: str
    description: str
    rev: str
    print_iteration: str
    make_buy: str
    status: str
    material_spec: str
    manufacturer: str
    manufacturer_pn: str
    folder: str
    notes: str
    checked: str  # the day a person last confirmed the record, or blank
    used_in: list[str]


class AttentionOut(BaseModel):
    """What the checks found about one part (blank: about the records as a whole)."""

    part_number: str
    description: str
    points: list[str]


class BoardUseOut(BaseModel):
    """A component on one of our boards: already used, but not a numbered part."""

    board: str
    board_rev: str
    refs: str
    value: str
    manufacturer: str
    mpn: str
    supplier_number: str
    footprint: str
    qty: str
    path: str


class DatasheetHitOut(BaseModel):
    path: str
    name: str
    part_number: str | None
    snippet: str


class PartSearchOut(BaseModel):
    ready: bool  # false until the registers have been imported
    total: int = 0
    parts: list[PartOut] = []
    on_boards: list[BoardUseOut] = []
    datasheets: list[DatasheetHitOut] = []


class PartLineOut(BaseModel):
    part_number: str
    description: str
    rev: str
    item: str
    qty: str
    unit: str
    estimate: str  # roughly how much, when the quantity is "as required"


class PartFileOut(BaseModel):
    path: str
    name: str
    archived: bool


class PartSourceOut(BaseModel):
    supplier: str
    supplier_order_number: str
    link: str
    pack_price: str
    pack_qty: str
    pack_unit: str  # blank for pieces
    unit_price: str
    minimum_order: str
    lead_time: str
    preferred: str
    last_checked: str


class PartRevOut(BaseModel):
    date: str
    from_rev: str
    to_rev: str
    what_changed: str
    why: str
    first_build_used: str


class PartStockOut(BaseModel):
    """What we had of a part the last time someone counted."""

    qty: str
    unit: str
    counted: str
    notes: str


class BoughtAheadOut(BaseModel):
    """Components bought for a board separately from its assembled price."""

    component: str
    description: str
    supplier: str
    per_board: str
    qty_bought: str
    qty_left: str
    unit_cost: str
    bought: str


class PartDetailOut(PartOut):
    class_name: str
    live_folder: str | None  # where it is on disk (store-relative)
    bom: list[PartLineOut]
    parents: list[PartLineOut]
    sources: list[PartSourceOut]
    history: list[PartRevOut]
    files: list[PartFileOut]
    open_points: list[str]
    on_hand: PartStockOut | None  # none: never counted
    bought_ahead: list[BoughtAheadOut]
