"""The project-context preamble every agent puts in front of a project question."""
from __future__ import annotations

_KIND_LABEL = {
    "note": "note",
    "decision": "decision",
    "task": "action item",
    "reminder": "reminder",
    "milestone": "milestone",
}


def _activity_line(a: dict) -> str:
    """One timeline item: "- [action item, done 2026-12-20 by Ana] Title: text
    (added 2026-12-01 by Jo)"."""
    kind = a.get("kind") or "item"
    tags = [_KIND_LABEL.get(kind, kind)]
    if a.get("status") == "done":
        done = "done"
        if a.get("done_on"):
            done += f" {a['done_on']}"
        if a.get("done_by"):
            done += f" by {a['done_by']}"
        tags.append(done)
    elif kind in ("task", "reminder", "milestone"):
        tags.append("open")
    if a.get("due_date"):
        tags.append(f"due {a['due_date']}")
    line = f"- [{', '.join(tags)}] {a.get('title', '')}".rstrip()
    if a.get("description"):
        line += f": {a['description']}"
    if a.get("note"):
        line += f" (note: {a['note']})"
    if a.get("added_on"):
        line += f" (added {a['added_on']}"
        line += f" by {a['added_by']})" if a.get("added_by") else ")"
    return line


def with_project_context(
    query: str, linked: list[dict], activities: list[dict]
) -> str:
    """Prepend a project-context preamble: the project's timeline items
    (notes/decisions/action items) and its linked files, framed so the agent
    uses these rather than the research log or documents."""
    if not linked and not activities:
        return query
    parts: list[str] = ["[Project context]"]
    if activities:
        parts.append(
            "Notes / decisions / action items / reminders / milestones the team "
            "added to this project's timeline. When asked about the project's "
            "notes, decisions, reminders, or action items, use THESE — they are "
            "timeline items, NOT entries in the research log (research-log.md) or "
            "the document files:"
        )
        parts += [_activity_line(a) for a in activities]
    if linked:
        parts.append(
            "Files linked into this project (treat as project materials; read "
            "them with read_file and cite their real path):"
        )
        parts += [f"- {lf['path']}" for lf in linked]
    parts.append("")
    parts.append(query)
    return "\n".join(parts)
