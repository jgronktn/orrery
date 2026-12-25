"""Status and history: where a set of containers stands and how it got there.

One read model over what people already record: timeline items, research logs, the
file store's git log, and shipments. Backs the agents' get_status_and_history
tool, so anyone can open an agent they have access to and pick up the work.
Conversations are private and never part of it.
"""
from __future__ import annotations

import re
import subprocess
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from orrery_lib import filestore
from orrery_lib.records.store import ENGINEERING

from . import projectstore
from .models import Catalog, Project, Shipment, Task, User
from .permissions import can_see_function
from .projects import _container_catalog_stmt, _container_rel_root

MAX_HISTORY = 150
_MAX_COMMITS = 1000
_MAX_TEXT = 1000

_KIND_LABEL = {"task": "action item"}
_HAS_OPEN_STATE = {"task", "reminder", "milestone"}
_FILE_ACTION = {"A": "added", "M": "changed", "D": "deleted", "R": "renamed", "C": "copied"}
_SKIP_FILES = {".gitkeep", projectstore.research_log_path_at("").name}
_LOG_ENTRY = re.compile(r"^- (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC — (.*?): (.*)$")


@dataclass
class _Report:
    since: datetime | None
    until: datetime | None
    events: list[tuple[datetime, dict]] = field(default_factory=list)

    def add(self, when: datetime, area: str, who: str | None, what: str, **more) -> None:
        if (self.since and when < self.since) or (self.until and when >= self.until):
            return
        entry = {
            "when": when.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M"),
            "area": area, "who": who, "what": what, **more,
        }
        self.events.append((when, {k: v for k, v in entry.items() if v not in (None, "")}))


def _clip(text: str | None) -> str | None:
    text = (text or "").strip()
    return text[:_MAX_TEXT] + " …" if len(text) > _MAX_TEXT else text or None


def _day_start(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def _task_events(tasks: list[Task], area: dict, names: dict, report: _Report) -> list[dict]:
    """Adds each item's events; returns the ones still open."""
    today = datetime.now(timezone.utc).date()
    still_open = []
    for t in tasks:
        label = _KIND_LABEL.get(t.kind, t.kind)
        due = t.due_date.isoformat() if t.due_date else None
        body = {"detail": _clip(t.description), "note": _clip(t.note)}
        done = t.status == "done"
        report.add(
            t.created_at, area[t.project_id], names.get(t.created_by),
            f"added {label}: {t.title}", **body, due=due,
            status="done (date not recorded)" if done and t.done_at is None else None,
        )
        if done and t.done_at is not None:
            report.add(
                t.done_at, area[t.project_id], names.get(t.done_by), f"finished {label}: {t.title}"
            )
        if not done and t.kind in _HAS_OPEN_STATE:
            still_open.append({
                "area": area[t.project_id], "kind": label, "title": t.title, **body,
                "due": due, "overdue": bool(t.due_date and t.due_date < today),
                "added_by": names.get(t.created_by), "added_on": t.created_at.date().isoformat(),
            })
    return still_open


def _log_events(folder: str, area: str, report: _Report) -> str | None:
    """Adds the research log's dated entries; returns the log's path if it has one."""
    path = projectstore.research_log_path_at(folder)
    if not path.is_file():
        return None
    section, entry = "", None

    def flush() -> None:
        if entry is not None:
            when, who, lines = entry
            report.add(
                when, area, who, f"research log ({section or 'no section'})",
                detail=_clip("\n".join(lines)),
            )

    for line in path.read_text(encoding="utf-8").splitlines():
        match = _LOG_ENTRY.match(line)
        if match or line.startswith("## "):
            flush()
            entry = None
        if match:
            when = datetime.strptime(match[1], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
            entry = (when, match[2], [match[3]])
        elif line.startswith("## "):
            section = line[3:].strip()
        elif entry is not None:
            entry[2].append(line)
    flush()
    return str(path.relative_to(filestore.FILES_ROOT))


def _file_events(area_of: dict[str, str], report: _Report) -> None:
    """Adds files added / changed / renamed / deleted, from the store's git log.
    `area_of` maps each container's folder to its name."""
    if not area_of:
        return
    proc = subprocess.run(
        ["git", "-C", str(filestore.FILES_ROOT), "-c", "core.quotepath=off", "log", "-M",
         "--name-status", f"-n{_MAX_COMMITS}", "--format=%x1e%aI%x1f%an%x1f%s%x1f%b%x1d",
         "--", *(f"{folder}/" for folder in area_of)],
        capture_output=True, text=True,
    )
    for commit in proc.stdout.split("\x1e")[1:]:
        head, _, files = commit.partition("\x1d")
        when, who, subject, body = head.split("\x1f", 3)  # not stripped: \x1f counts as space
        if subject.startswith("records: ") and body.strip() and ENGINEERING in area_of:
            # A change to the engineering records says what it did better than its files do.
            report.add(datetime.fromisoformat(when), area_of[ENGINEERING], who,
                       f"changed the engineering records: {subject[9:]}", detail=_clip(body))
            continue
        grouped: dict[tuple[str, str], list[str]] = {}
        for line in files.splitlines():
            if not line.strip():
                continue
            action, *paths = line.split("\t")
            path = paths[-1]
            if path.rsplit("/", 1)[-1] in _SKIP_FILES:
                continue
            folder = next((f for f in area_of if path.startswith(f + "/")), None)
            if folder is None:
                continue
            shown = path if len(paths) == 1 else f"{paths[0]} → {path}"
            verb = _FILE_ACTION.get(action[:1], "changed")
            grouped.setdefault((area_of[folder], verb), []).append(shown)
        for (area, verb), files in grouped.items():
            what = f"{verb} file" if len(files) == 1 else f"{verb} {len(files)} files"
            shown = ", ".join(files[:5]) + (", …" if len(files) > 5 else "")
            report.add(datetime.fromisoformat(when), area, who, what, detail=shown)


def _shipments(containers: list[Project], db: DbSession) -> list[Shipment]:
    """Every shipment when Operations is in view, else those linked to a project."""
    if any(c.kind == "function_stream" and c.function == "ops" for c in containers):
        return list(db.scalars(select(Shipment)))
    ids = [c.id for c in containers if c.kind == "project"]
    return list(db.scalars(select(Shipment).where(Shipment.project_id.in_(ids))))


def _shipment_events(rows: list[Shipment], area: dict, names: dict, report: _Report) -> list[dict]:
    """Adds each shipment; returns the ones not yet delivered or cancelled."""
    still_open = []
    for s in rows:
        where = area.get(s.project_id) or "Operations"
        way = "outbound" if s.direction == "outbound" else "inbound"
        facts = " · ".join(
            p for p in (
                s.contents, " ".join(x for x in (s.carrier, s.tracking_number) if x),
                f"PO/ref {s.po_ref}" if s.po_ref else "", f"shipped {s.shipped_on}",
                f"received {s.received_on}" if s.received_on else "",
            ) if p
        )
        title = f"{way} shipment: {s.counterparty or 'unknown'}"
        report.add(
            s.created_at, where, names.get(s.created_by), f"logged {title}",
            detail=_clip(facts), note=_clip(s.notes), status=s.status,
        )
        if s.status not in ("delivered", "cancelled"):
            still_open.append({
                "area": where, "kind": "shipment", "title": title, "detail": _clip(facts),
                "note": _clip(s.notes), "status": s.status, "added_by": names.get(s.created_by),
                "added_on": s.created_at.date().isoformat(),
            })
    return still_open


def build_status(
    containers: list[Project], user: User, db: DbSession,
    *, shipments: bool, since: date | None = None, until: date | None = None,
) -> dict:
    """The report for `containers`, which the caller has checked `user` can see.
    `shipments`: include Operations' shipment records (if the user can see them).
    `since` / `until` (inclusive days, UTC) bound the history, not what's open."""
    report = _Report(
        since=_day_start(since) if since else None,
        until=_day_start(until) + timedelta(days=1) if until else None,
    )
    area: dict[uuid.UUID, str] = {c.id: c.name for c in containers}
    names = dict(db.execute(select(User.id, User.display_name)).all())

    tasks = list(db.scalars(select(Task).where(Task.project_id.in_(area))))
    open_items = _task_events(tasks, area, names, report)
    logs = {
        c.name: log for c in containers
        if (log := _log_events(_container_rel_root(c), c.name, report))
    }
    _file_events({_container_rel_root(c): c.name for c in containers}, report)
    if shipments and can_see_function(user, "ops"):
        open_items += _shipment_events(_shipments(containers, db), area, names, report)

    open_items.sort(key=lambda i: (i.get("due") is None, i.get("due") or "", i["added_on"]))
    report.events.sort(key=lambda e: e[0], reverse=True)
    file_notes = [
        {"area": c.name, "file": cat.path, "note": _clip(cat.note)}
        for c in containers
        for cat in db.scalars(
            _container_catalog_stmt(c).where(Catalog.note.is_not(None)).order_by(Catalog.path)
        )
    ]
    return {
        "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "areas": [
            {
                "name": c.name,
                "kind": "project" if c.kind == "project" else "function",
                "description": c.description,
                "folder": _container_rel_root(c),
                "open_items": sum(i["area"] == c.name for i in open_items),
            }
            for c in containers
        ],
        "open_items": [{k: v for k, v in i.items() if v not in (None, "", False)} for i in open_items],
        "history": [entry for _, entry in report.events[:MAX_HISTORY]],
        "history_left_out": max(0, len(report.events) - MAX_HISTORY),
        "file_notes": file_notes,
        "research_logs": logs,
    }
