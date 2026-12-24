"""Filesystem side of projects: create each project's folder tree and seed
its research log. Reuses orrery_lib.filestore (FILES_ROOT + git commits).

Layout created per project:

    projects/<slug>/
    ├── research-log.md          # seeded with the 4 sections
    ├── drafts/                  # cross-functional drafts
    ├── engineering/             # engineering-function artifacts
    ├── marketing/               # placeholder (future agent)
    ├── manufacturing/           # placeholder (future agent)
    └── decisions/               # cross-functional decision records
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email import message_from_bytes
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from pathlib import Path

from orrery_lib import filestore


def _clean_header(value: str | None) -> str | None:
    """Decode RFC 2047 encoded-words and collapse header folding (\\r\\n +
    indent) into single spaces, so addresses/subjects read cleanly."""
    if not value:
        return None
    try:
        value = str(make_header(decode_header(value)))
    except Exception:
        pass
    return re.sub(r"\s+", " ", value).strip() or None

# Extension → node type (mirrors the timeline design's type map).
_TYPE_BY_EXT = {
    **{e: "code" for e in ("tsx", "ts", "jsx", "js", "mjs", "cjs", "sh", "go", "rs", "py")},
    **{e: "style" for e in ("css", "scss", "sass", "less")},
    **{e: "markup" for e in ("html", "htm")},
    **{e: "data" for e in ("json", "yaml", "yml", "toml", "lock", "env", "csv")},
    **{e: "doc" for e in ("md", "mdx", "txt", "pdf", "odt", "docx")},
    **{e: "image" for e in ("svg", "png", "jpg", "jpeg", "gif", "webp", "ico", "mp4")},
}


def _type_for_ext(ext: str) -> str:
    return _TYPE_BY_EXT.get(ext.lower(), "other")

SUBDIRS = ["drafts", "engineering", "marketing", "manufacturing", "decisions"]

RESEARCH_LOG_TEMPLATE = """# Project: {name}

## Engineering

## Marketing

## Manufacturing / Ops

## Decisions
"""


def project_dir(slug: str):
    return filestore.FILES_ROOT / "projects" / slug


def research_log_path(slug: str):
    return project_dir(slug) / "research-log.md"


_TREE_SKIP = {".git", ".gitkeep", ".DS_Store"}


def build_tree(path: Path, name: str) -> dict:
    """Walk a directory into a nested {name, children?} tree — folders carry a
    children list, files don't (the explorer engine keys folder-ness on that).
    Skips VCS/placeholder noise."""
    node: dict = {"name": name, "store_path": str(path.relative_to(filestore.FILES_ROOT))}
    if path.is_dir():
        children: list[dict] = []
        for child in sorted(path.iterdir(), key=lambda p: p.name.lower()):
            if child.name in _TREE_SKIP:
                continue
            children.append(build_tree(child, child.name))
        node["children"] = children
    return node


def create_project_tree(
    slug: str,
    name: str,
    *,
    author_name: str | None = None,
    author_email: str | None = None,
) -> None:
    """Create the project's folder structure + seeded research log, then
    git-commit. Idempotent: only creates what's missing."""
    root = project_dir(slug)
    new_paths: list[str] = []

    for sub in SUBDIRS:
        d = root / sub
        d.mkdir(parents=True, exist_ok=True)
        keep = d / ".gitkeep"
        if not keep.exists():
            keep.write_text("", encoding="utf-8")
            new_paths.append(str(keep.relative_to(filestore.FILES_ROOT)))

    log = research_log_path(slug)
    if not log.exists():
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(RESEARCH_LOG_TEMPLATE.format(name=name), encoding="utf-8")
        new_paths.append(str(log.relative_to(filestore.FILES_ROOT)))

    if new_paths:
        filestore.git_commit(
            new_paths,
            f"projects: initialize folder structure for {slug}",
            author_name=author_name,
            author_email=author_email,
        )


# A project's facet vocabulary = its cross-functional area subfolders.
PROJECT_FACETS = tuple(SUBDIRS)


def facet_from_relparts(parts) -> str | None:
    """Facet = the first subfolder under the container root (a nested file).
    Files at the root, or catalog-managed drops in attachments/, have none."""
    if len(parts) > 1 and parts[0] != "attachments":
        return parts[0]
    return None


def project_files(slug: str) -> list[dict]:
    """Timeline file-nodes for a project folder (projects/<slug>/)."""
    return folder_files(f"projects/{slug}")


# Per folder: the commit it was last read at, and when git added each path. A full
# read walks the store's whole history, which grows with every upload.
_added_at: dict[str, tuple[str, dict[str, tuple[str, int]]]] = {}


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(filestore.FILES_ROOT), *args], capture_output=True, text=True
    )


def _add_dates(rel_root: str) -> dict[str, tuple[str, int]]:
    """{store path → (short hash, unix time) of the commit that first added it}.
    Remembered between calls; a new commit costs a read of just what's new."""
    head = _git("rev-parse", "--verify", "-q", "HEAD").stdout.strip()
    if not head:
        return {}
    seen, known = _added_at.get(rel_root, ("", {}))
    if seen == head:
        return known
    # Anything but new commits on top (e.g. a restored backup) means a full read.
    if not seen or _git("merge-base", "--is-ancestor", seen, head).returncode != 0:
        seen, known = "", {}

    proc = _git(
        "log", "--diff-filter=A", "--name-only", "--format=__C__|%h|%at",
        f"{seen}..{head}" if seen else head, "--", f"{rel_root}/",
    )
    if proc.returncode != 0:
        return known
    # git log is newest-first, so overwriting leaves the EARLIEST add for each path.
    added: dict[str, tuple[str, int]] = {}
    cur: tuple[str, int] | None = None
    for line in proc.stdout.splitlines():
        if line.startswith("__C__|"):
            _, h, ts = line.split("|")
            cur = (h, int(ts))
        elif line.strip() and cur is not None:
            added[line.strip()] = cur
    added.update(known)
    _added_at[rel_root] = (head, added)
    return added


def folder_files(rel_root: str) -> list[dict]:
    """List a folder's files as timeline nodes, timestamped by the git commit
    that ADDED each one (batch = that commit). `rel_root` is relative to
    FILES_ROOT — e.g. "projects/<slug>" (a project) or "engineering" (a
    function stream). Uncommitted files fall back to mtime; `.gitkeep` and
    `attachments/` (catalog-managed) are skipped."""
    root = filestore.FILES_ROOT / rel_root
    if not root.exists():
        return []

    added = _add_dates(rel_root)
    nodes: list[dict] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.name == ".gitkeep":
            continue
        # Dropped attachments are represented by the project_documents table
        # (with their own timeline date), so skip them in the git scan.
        relparts = p.relative_to(root).parts
        if relparts[0] == "attachments":
            continue
        rel = str(p.relative_to(filestore.FILES_ROOT))
        ext = p.suffix.lstrip(".").lower()
        commit = added.get(rel)
        if commit is not None:
            batch, time_ms = commit[0], commit[1] * 1000
        else:
            batch, time_ms = "local", int(p.stat().st_mtime * 1000)
        nodes.append(
            {
                "id": f"file:{rel}",
                "kind": "file",
                "name": p.name,
                "path": str(p.relative_to(root)),
                "ext": ext or None,
                "type": _type_for_ext(ext),
                "size": p.stat().st_size,
                "time": time_ms,
                "desc": None,
                "batch": batch,
                "attached": False,
                "status": None,
                "facet": facet_from_relparts(relparts),
            }
        )
    return nodes


# ── Dropped attachments (drag-and-drop onto the timeline) ───────────


def _safe_name(name: str) -> str:
    base = name.replace("\\", "/").split("/")[-1]
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return (cleaned or "file")[:200]


def _unique(directory: Path, filename: str) -> Path:
    target = directory / filename
    if not target.exists():
        return target
    stem, dot, ext = filename.partition(".")
    i = 1
    while True:
        cand = directory / f"{stem}-{i}{dot}{ext}"
        if not cand.exists():
            return cand
        i += 1


def save_to(
    rel_root: str,
    filename: str,
    data: bytes,
    *,
    subdir: str | None = None,
    author_name: str | None = None,
    author_email: str | None = None,
) -> tuple[str, str]:
    """Save a file (unique on collision) and git-commit. By default lands in
    <rel_root>/attachments/; pass `subdir` (a FILES_ROOT-relative folder, e.g. a
    tree folder the user dropped onto) to place it there instead. `rel_root` is
    FILES_ROOT-relative — e.g. "projects/<slug>" or a function folder
    ("engineering"). Returns (FILES_ROOT-relative path, name)."""
    directory = (
        filestore.FILES_ROOT / subdir
        if subdir
        else filestore.FILES_ROOT / rel_root / "attachments"
    )
    directory.mkdir(parents=True, exist_ok=True)
    target = _unique(directory, _safe_name(filename))
    target.write_bytes(data)
    rel = str(target.relative_to(filestore.FILES_ROOT))
    filestore.git_commit(
        [rel], f"{rel_root}: add attachment {target.name}",
        author_name=author_name, author_email=author_email,
    )
    return rel, target.name


def delete_at(
    rel_path: str,
    *,
    author_name: str | None = None,
    author_email: str | None = None,
) -> None:
    """Remove a file by its FILES_ROOT-relative path + git-commit the deletion
    (history retains it). Works for any container."""
    target = filestore.FILES_ROOT / rel_path
    name = target.name
    if target.exists():
        target.unlink()
    filestore.git_commit(
        [rel_path], f"remove attachment {name}",
        author_name=author_name, author_email=author_email,
    )


def save_upload(
    slug: str,
    filename: str,
    data: bytes,
    *,
    author_name: str | None = None,
    author_email: str | None = None,
) -> tuple[str, str]:
    """Save a dropped file under projects/<slug>/attachments/ (unique on
    collision) and git-commit it. Returns (path-relative-to-project, name)."""
    directory = project_dir(slug) / "attachments"
    directory.mkdir(parents=True, exist_ok=True)
    target = _unique(directory, _safe_name(filename))
    target.write_bytes(data)
    rel = str(target.relative_to(filestore.FILES_ROOT))
    filestore.git_commit(
        [rel],
        f"projects/{slug}: add attachment {target.name}",
        author_name=author_name,
        author_email=author_email,
    )
    return str(target.relative_to(project_dir(slug))), target.name


def delete_upload(
    slug: str,
    rel_to_project: str,
    *,
    author_name: str | None = None,
    author_email: str | None = None,
) -> None:
    """Remove a dropped file from the store and git-commit the deletion.
    Git history still retains it, so it's recoverable."""
    target = project_dir(slug) / rel_to_project
    rel = str(target.relative_to(filestore.FILES_ROOT))
    if target.exists():
        target.unlink()
    # `git add <path>` stages a deletion for a tracked file (git ≥ 2.0).
    filestore.git_commit(
        [rel],
        f"projects/{slug}: remove attachment {target.name}",
        author_name=author_name,
        author_email=author_email,
    )


@dataclass
class EmailMeta:
    """Header details pulled from a .eml for cataloging."""

    date: datetime | None = None
    subject: str | None = None
    sender: str | None = None
    to: str | None = None
    cc: str | None = None
    attachments: list[str] = field(default_factory=list)

    def description(self) -> str | None:
        """A compact multi-line summary for the catalog description."""
        lines = []
        if self.sender:
            lines.append(f"From: {self.sender}")
        if self.to:
            lines.append(f"To: {self.to}")
        if self.cc:
            lines.append(f"Cc: {self.cc}")
        if self.attachments:
            lines.append("Attachments: " + ", ".join(self.attachments))
        return "\n".join(lines) or None


def parse_eml(data: bytes) -> EmailMeta:
    """Pull header details (date, subject, sender, recipients, attachment
    filenames) from raw .eml bytes."""
    msg = message_from_bytes(data)
    when: datetime | None = None
    raw = msg.get("Date")
    if raw:
        try:
            when = parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            when = None
    if when is not None and when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    attachments = [
        name
        for part in msg.walk()
        if part.get_content_disposition() == "attachment"
        and (name := _clean_header(part.get_filename()))
    ]
    return EmailMeta(
        date=when,
        subject=_clean_header(msg.get("Subject")),
        sender=_clean_header(msg.get("From")),
        to=_clean_header(msg.get("To")),
        cc=_clean_header(msg.get("Cc")),
        attachments=attachments,
    )


def research_log_path_at(rel_root: str) -> Path:
    """research-log.md for ANY container folder (FILES_ROOT-relative), e.g.
    "projects/<slug>" (a project) or "engineering" (a function stream)."""
    return filestore.FILES_ROOT / rel_root / "research-log.md"


def ensure_research_log(
    rel_root: str,
    name: str,
    *,
    author_name: str | None = None,
    author_email: str | None = None,
) -> Path:
    """Return the container's research log, seeding it from the template (and
    git-committing) if it doesn't exist yet. Lets any container — a project OR
    a function stream — accumulate research notes on demand instead of only the
    ones created with a full project tree."""
    path = research_log_path_at(rel_root)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(RESEARCH_LOG_TEMPLATE.format(name=name), encoding="utf-8")
        filestore.git_commit(
            [str(path.relative_to(filestore.FILES_ROOT))],
            f"{rel_root}: seed research log",
            author_name=author_name,
            author_email=author_email,
        )
    return path


def read_research_log(rel_root: str, name: str) -> str:
    """Read a container's research log, seeding an empty one if it's missing."""
    return ensure_research_log(rel_root, name).read_text(encoding="utf-8")


def append_research_log(
    rel_root: str, name: str, section: str, content: str, attribution: str
) -> str:
    """Append a timestamped, attributed bullet under the named section, seeding
    the log — and the section heading — on demand so a reasonable request never
    silently fails. Append-only; humans edit the Markdown by hand. Returns the
    new log text."""
    path = ensure_research_log(rel_root, name)
    lines = path.read_text(encoding="utf-8").splitlines()

    # Find the "## <section>" heading (loose, case-insensitive match). If the
    # section isn't present, add it at the end so the note still lands instead
    # of erroring out (and the agent then claiming a write that didn't happen).
    heading_idx = None
    for i, line in enumerate(lines):
        if line.startswith("## ") and section.lower() in line[3:].strip().lower():
            heading_idx = i
            break
    if heading_idx is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"## {section}")
        heading_idx = len(lines) - 1

    # End of section = next "## " heading or EOF.
    end = len(lines)
    for j in range(heading_idx + 1, len(lines)):
        if lines[j].startswith("## "):
            end = j
            break
    # Insert just after the last non-blank line of the section.
    insert_at = end
    while insert_at - 1 > heading_idx and lines[insert_at - 1].strip() == "":
        insert_at -= 1

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    entry = f"- {stamp} — {attribution}: {content}"
    lines = lines[:insert_at] + [entry] + lines[insert_at:]
    new_text = "\n".join(lines).rstrip() + "\n"
    path.write_text(new_text, encoding="utf-8")
    filestore.git_commit(
        [str(path.relative_to(filestore.FILES_ROOT))],
        f"{rel_root}: research-log append to {section}",
    )
    return new_text
