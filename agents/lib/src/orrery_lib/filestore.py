"""Local-filesystem document store — the replacement for Google Drive.

Files live under ORRERY_FILES_ROOT (default /var/lib/orrery/files). This
module is the agent's read/write surface over that tree:

  - search(): filename + text-content match (PDFs are matched by filename
    only — they are NOT extracted, preserving the finder-not-oracle rule).
  - read():   extract text for Markdown/text/Word; for binaries return a
    pointer to the file's location rather than its bytes.
  - write_text() / save_bytes(): create a NEW file (unique name on
    collision) and make a git commit recording the change.

Versioning: the tree is a git repo; every write commits with the agent's
identity. No Drive API anywhere here.
"""
from __future__ import annotations

import fcntl
import io
import os
import re
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

FILES_ROOT = Path(os.environ.get("ORRERY_FILES_ROOT", "/var/lib/orrery/files"))
ENGINEERING_ROOT = FILES_ROOT / "engineering"

# Commit identity for agent-initiated writes (override for user-initiated).
GIT_AUTHOR_NAME = os.environ.get("ORRERY_GIT_AUTHOR_NAME", "Orrery Engineering Agent")
GIT_AUTHOR_EMAIL = os.environ.get("ORRERY_GIT_AUTHOR_EMAIL", "agent@orrery.local")

_TEXT_EXT = {".md", ".markdown", ".txt", ".csv", ".tsv"}
_DOCX_EXT = {".docx"}
_PDF_EXT = {".pdf"}
_XLSX_EXT = {".xlsx"}
_ODT_EXT = {".odt"}
_EML_EXT = {".eml"}
_SNIPPET_CHARS = 240

# Cap the text we store/index per file. A multi-MB data file (e.g. a 48 MB CSV
# current-log) would otherwise store tens of millions of chars in `extracted_text`
# and overflow Postgres's 1 MB tsvector ceiling on insert. 1 M chars (~150 pages)
# covers any real document; the catalog's tsvector caps its own input again as a
# hard backstop (see the cap_catalog_tsv migration).
MAX_EXTRACT_CHARS = 1_000_000
_TRUNCATION_MARKER = "\n\n[... text truncated for indexing ...]"

# Bulk data files (CSV/TSV measurement logs, exports) past this size are numeric
# dumps with ~no semantic-search value. Catalog them by name/path but skip the
# expensive text extraction + embedding of megabytes of numbers. Smaller data
# files (BOMs, parts tables) are still extracted so their contents stay searchable.
_DATA_EXT = {".csv", ".tsv"}
MAX_DATA_EXTRACT_BYTES = 1_000_000  # ~1 MB

# search_files greps the body of only the cheap-to-read text formats. PDFs and
# Office docs match on filename — their body text is served by the semantic
# index (search_docs), which is built once at ingestion. This keeps a keyword
# search from re-extracting every PDF (pdfplumber, page by page) on every call,
# which turned a whole-corpus search into a multi-minute crawl.
_SEARCH_CONTENT_EXT = _TEXT_EXT | _EML_EXT
# Backstop so a pathological corpus can never stall a request.
_SEARCH_TIME_BUDGET_S = 8.0
_SEARCH_MAX_FILES = 4000

# Skipped when listing/searching a directory (VCS + placeholder noise).
_DIR_SKIP = {".git", ".gitkeep", ".DS_Store"}


@dataclass
class FileHit:
    """One search result. `path` is relative to the search root."""

    path: str
    name: str
    snippet: str = ""


# ── path safety + naming ────────────────────────────────────────────


def _resolve(root: Path, relpath: str) -> Path:
    """Resolve relpath under root, refusing anything that escapes it."""
    p = (root / relpath).resolve()
    root_r = root.resolve()
    if p != root_r and root_r not in p.parents:
        raise ValueError(f"path escapes the store root: {relpath!r}")
    return p


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._ -]+", "_", name).strip() or "untitled"
    return cleaned


def _unique_path(directory: Path, filename: str) -> Path:
    target = directory / filename
    if not target.exists():
        return target
    stem, suffix = os.path.splitext(filename)
    i = 1
    while True:
        cand = directory / f"{stem}-{i}{suffix}"
        if not cand.exists():
            return cand
        i += 1


# ── text extraction ─────────────────────────────────────────────────


def _docx_to_text(data: bytes) -> str:
    import docx  # python-docx

    document = docx.Document(io.BytesIO(data))
    lines = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                lines.append(" | ".join(cells))
    return "\n".join(lines).strip()


def _pdf_to_text(data: bytes) -> str:
    import pdfplumber

    out: list[str] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            out.append(page.extract_text() or "")
    return "\n\n".join(out).strip()


def _xlsx_to_text(data: bytes) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    lines: list[str] = []
    for ws in wb.worksheets:
        lines.append(f"# {ws.title}")
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) for c in row if c is not None]
            if cells:
                lines.append(" | ".join(cells))
    wb.close()
    return "\n".join(lines).strip()


def _odt_to_text(data: bytes) -> str:
    from odf import teletype
    from odf.opendocument import load

    doc = load(io.BytesIO(data))
    lines: list[str] = []

    # Walk the body in document order, emitting one line per paragraph/heading.
    # (getElementsByType(P)+getElementsByType(H) would float all headings above
    # all paragraphs; a recursive walk preserves the real order, including text
    # nested in tables/lists/frames.)
    def walk(node) -> None:
        for child in getattr(node, "childNodes", []):
            qname = getattr(child, "qname", None)
            if qname is not None and qname[1] in ("p", "h"):
                text = teletype.extractText(child)
                if text.strip():
                    lines.append(text)
            else:
                walk(child)

    walk(doc.text)
    return "\n".join(lines).strip()


def _html_to_text(html: str) -> str:
    """Crude HTML → text: drop script/style, strip tags, unescape entities.
    Good enough for reading an HTML email body; no dependency added."""
    import html as _html

    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", html)
    text = re.sub(r"(?is)<(br|/p|/div|/tr|/li)\s*>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = _html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n[ \t]+", "\n", text).strip()


def _eml_to_text(data: bytes) -> str:
    """Render a .eml message as readable text: the key headers, then the
    plain-text body (falling back to a stripped HTML body), then a list of
    any attachment filenames."""
    from email import message_from_bytes
    from email.policy import default

    msg = message_from_bytes(data, policy=default)

    header_lines = [
        f"{h}: {msg[h]}" for h in ("From", "To", "Cc", "Date", "Subject") if msg[h]
    ]

    plain: str | None = None
    html: str | None = None
    attachments: list[str] = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        if part.get_content_disposition() == "attachment":
            if part.get_filename():
                attachments.append(part.get_filename())
            continue
        ctype = part.get_content_type()
        if ctype == "text/plain" and plain is None:
            plain = part.get_content()
        elif ctype == "text/html" and html is None:
            html = part.get_content()

    body = plain if plain is not None else (_html_to_text(html) if html else "")

    out = "\n".join(header_lines)
    if attachments:
        out += "\nAttachments: " + ", ".join(attachments)
    return (out + "\n\n" + (body or "").strip()).strip()


def extract_text(path: Path) -> str | None:
    """Deterministic text extraction for catalog/search (Tier 0). Returns None
    for binaries we can't read here (images, archives), OCR-only PDFs, and large
    data dumps (CSV/TSV over MAX_DATA_EXTRACT_BYTES) — those are cataloged by
    name/path only, not by content."""
    ext = path.suffix.lower()
    if ext in _DATA_EXT:
        try:
            if path.stat().st_size > MAX_DATA_EXTRACT_BYTES:
                return None  # large data dump: catalog by name/path only
        except OSError:
            return None
    try:
        if ext in _TEXT_EXT:
            text = path.read_text(encoding="utf-8", errors="replace")
        elif ext in _DOCX_EXT:
            text = _docx_to_text(path.read_bytes())
        elif ext in _PDF_EXT:
            text = _pdf_to_text(path.read_bytes()) or None
        elif ext in _XLSX_EXT:
            text = _xlsx_to_text(path.read_bytes()) or None
        elif ext in _ODT_EXT:
            text = _odt_to_text(path.read_bytes()) or None
        elif ext in _EML_EXT:
            text = _eml_to_text(path.read_bytes()) or None
        else:
            return None
    except Exception:
        return None  # never let extraction failure block cataloging
    if text and len(text) > MAX_EXTRACT_CHARS:
        text = text[:MAX_EXTRACT_CHARS] + _TRUNCATION_MARKER
    return text


def _snippet(text: str, terms: list[str]) -> str:
    low = text.lower()
    pos = min((low.find(t) for t in terms if t in low), default=-1)
    if pos < 0:
        return text[:_SNIPPET_CHARS].strip()
    start = max(0, pos - 60)
    return text[start : start + _SNIPPET_CHARS].strip().replace("\n", " ")


# ── search / read ───────────────────────────────────────────────────


def search(
    root: Path, query: str, k: int = 5, *, deadline: float | None = None
) -> list[FileHit]:
    """Filename + text-content search. All query terms must appear in the
    filename or — for cheap text formats (Markdown/txt/csv/eml) — the file's
    text. Filename matches rank higher. PDFs/Office docs match on filename only;
    their body is searchable via the semantic index (search_docs), so a keyword
    search never re-extracts every PDF. Bounded by a file-count budget and by
    `deadline` (time.monotonic(); defaults to the standard time budget)."""
    terms = [t for t in query.lower().split() if t]
    if not terms or not root.exists():
        return []
    if deadline is None:
        deadline = time.monotonic() + _SEARCH_TIME_BUDGET_S
    scored: list[tuple[int, FileHit]] = []
    scanned = 0
    for p in root.rglob("*"):
        if not p.is_file() or p.name == ".gitkeep":
            continue
        scanned += 1
        if scanned > _SEARCH_MAX_FILES or time.monotonic() > deadline:
            break
        name_l = p.name.lower()
        text = extract_text(p) if p.suffix.lower() in _SEARCH_CONTENT_EXT else None
        haystack = name_l + "\n" + (text.lower() if text else "")
        if not all(t in haystack for t in terms):
            continue
        in_name = all(t in name_l for t in terms)
        snip = "" if text is None else _snippet(text, terms)
        scored.append(
            (2 if in_name else 1, FileHit(path=str(p.relative_to(root)), name=p.name, snippet=snip))
        )
    scored.sort(key=lambda s: (-s[0], s[1].path))
    return [hit for _, hit in scored[:k]]


def read(root: Path, relpath: str) -> str:
    p = _resolve(root, relpath)
    if not p.is_file():
        raise FileNotFoundError(relpath)
    text = extract_text(p)
    if text is None:
        return (
            f"[{p.name}] is a binary file ({p.suffix or 'no ext'}). It is stored "
            f"at '{relpath}' on the file server — open it directly; its contents "
            "are not extracted."
        )
    return text


def list_dir(root: Path, relpath: str = "") -> list[dict]:
    """List the immediate entries of a directory under `root`. Returns a dict
    per entry with `name`, `type` ('dir' or 'file'), and `path` (relative to
    root). Folders sort first, then files, both alphabetical. Raises
    NotADirectoryError if `relpath` is a file, FileNotFoundError if missing."""
    p = _resolve(root, relpath)
    if not p.exists():
        raise FileNotFoundError(relpath)
    if not p.is_dir():
        raise NotADirectoryError(relpath)
    entries: list[dict] = []
    for child in sorted(p.iterdir(), key=lambda c: (c.is_file(), c.name.lower())):
        if child.name in _DIR_SKIP:
            continue
        entries.append(
            {
                "name": child.name,
                "type": "file" if child.is_file() else "dir",
                "path": str(child.relative_to(root)),
            }
        )
    return entries


# ── writes (with git versioning) ────────────────────────────────────


_LOCK_WAIT = 60.0  # seconds
_held = threading.local()


@contextmanager
def write_lock() -> Iterator[None]:
    """One writer at a time, across threads and containers: a commit takes everything
    staged, so two writers at once would mix their files. Taking it again inside
    itself is fine."""
    if getattr(_held, "depth", 0):
        _held.depth += 1
        try:
            yield
        finally:
            _held.depth -= 1
        return
    with open(FILES_ROOT / ".git" / "orrery-write.lock", "a") as f:
        deadline = time.monotonic() + _LOCK_WAIT
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise TimeoutError("another change to the files is still being saved; try again") from None
                time.sleep(0.05)
        _held.depth = 1
        try:
            yield
        finally:
            _held.depth = 0  # closing the file releases the lock


def git_commit(
    rel_paths: list[str],
    message: str,
    *,
    author_name: str | None = None,
    author_email: str | None = None,
) -> None:
    """Stage paths and commit in the FILES_ROOT repo. Defaults to the agent
    identity; pass author_name/email to attribute a user- or system-initiated
    write."""
    name = author_name or GIT_AUTHOR_NAME
    email = author_email or GIT_AUTHOR_EMAIL
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": name,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name,
        "GIT_COMMITTER_EMAIL": email,
    }
    base = ["git", "-C", str(FILES_ROOT)]
    with write_lock():
        subprocess.run([*base, "add", *rel_paths], check=True, env=env, capture_output=True)
        result = subprocess.run(
            [*base, "commit", "-m", message], env=env, capture_output=True, text=True
        )
    if result.returncode != 0 and "nothing to commit" not in (
        result.stdout + result.stderr
    ):
        raise RuntimeError(f"git commit failed: {result.stderr or result.stdout}")


def write_text(rel_dir: str, filename: str, content: str, message: str) -> FileHit:
    """Write a NEW text file under FILES_ROOT/rel_dir, unique on collision,
    then commit. Returns a hit with the path relative to FILES_ROOT."""
    directory = _resolve(FILES_ROOT, rel_dir)
    directory.mkdir(parents=True, exist_ok=True)
    target = _unique_path(directory, _safe_filename(filename))
    target.write_text(content, encoding="utf-8")
    rel = str(target.relative_to(FILES_ROOT))
    git_commit([rel], message)
    return FileHit(path=rel, name=target.name)


def save_bytes(rel_dir: str, filename: str, data: bytes, message: str) -> FileHit:
    """Write a NEW binary file under FILES_ROOT/rel_dir, unique on
    collision, then commit. Returns a hit with the FILES_ROOT-relative path."""
    directory = _resolve(FILES_ROOT, rel_dir)
    directory.mkdir(parents=True, exist_ok=True)
    target = _unique_path(directory, _safe_filename(filename))
    target.write_bytes(data)
    rel = str(target.relative_to(FILES_ROOT))
    git_commit([rel], message)
    return FileHit(path=rel, name=target.name)


# ── the agent's reader ──────────────────────────────────────────────


class FileStoreReader:
    """Read-only search/read/list over one or more roots under the store.

    Paths passed in and returned are relative to FILES_ROOT (e.g.
    'engineering/specs/x.pdf', 'projects/leak-sensor/attachments/m.eml') so
    they are unambiguous across roots and consistent with the rest of the
    system. Access is bounded to the configured roots — the agent cannot read
    outside them (other functions' folders stay invisible). `readable` folders
    can be opened by path too, but aren't searched or listed at the top level."""

    def __init__(self, roots: list[Path] | Path, readable: list[Path] | None = None):
        if isinstance(roots, Path):
            roots = [roots]
        self.base = FILES_ROOT.resolve()
        self.readable = [r.resolve() for r in readable or []]
        seen: set[Path] = set()
        self.roots: list[Path] = []
        for r in roots:
            rr = r.resolve()
            if rr not in seen:
                seen.add(rr)
                self.roots.append(rr)

    def _within_roots(self, p: Path) -> bool:
        return any(p == r or r in p.parents for r in [*self.roots, *self.readable])

    def search(self, query: str, k: int = 5) -> list[FileHit]:
        """Up to k hits, in root order. Every root's best hit gets a place before
        any root's second, so one busy folder can't hide the others."""
        deadline = time.monotonic() + _SEARCH_TIME_BUDGET_S  # shared by all roots
        ranked: list[tuple[int, int, FileHit]] = []  # (rank within root, root, hit)
        seen: set[str] = set()
        for i, r in enumerate(self.roots):
            for rank, h in enumerate(search(r, query, k=k, deadline=deadline)):
                rel = str((r / h.path).relative_to(self.base))
                if rel not in seen:
                    seen.add(rel)
                    hit = FileHit(path=rel, name=h.name, snippet=h.snippet)
                    ranked.append((rank, i, hit))
        best = [t for t in ranked if t[0] == 0]
        rest = [t for t in ranked if t[0] > 0]
        kept = sorted((best + rest)[:k], key=lambda t: (t[1], t[0]))
        return [hit for _, _, hit in kept]

    def read(self, path: str) -> str:
        p = _resolve(self.base, path)
        if not self._within_roots(p):
            raise FileNotFoundError(path)
        return read(self.base, path)

    def locate(self, path: str) -> Path:
        """The file at `path`, for a tool that parses it itself."""
        p = _resolve(self.base, path)
        if not self._within_roots(p) or not p.is_file():
            raise FileNotFoundError(path)
        return p

    def list_dir(self, path: str = "") -> list[dict]:
        if not path or path in (".", "/"):
            # Top level: present each configured root as a browsable folder.
            return [
                {"name": r.name, "type": "dir", "path": str(r.relative_to(self.base))}
                for r in self.roots
                if r.is_dir()
            ]
        p = _resolve(self.base, path)
        if not self._within_roots(p):
            raise FileNotFoundError(path)
        return list_dir(self.base, path)


def build_engineering_reader() -> FileStoreReader:
    """Default/CLI reader: the engineering reference corpus only."""
    return FileStoreReader(ENGINEERING_ROOT)


def build_reader(
    folders: list[str],
    *,
    extra_paths: list[str] | None = None,
    also_readable: list[str] | None = None,
) -> FileStoreReader:
    """Reader over the given FILES_ROOT-relative folders (AgentScope.folders),
    most relevant first. `extra_paths` are individual files (e.g. specs linked
    into a project from another function's corpus) the agent can read exactly.
    `also_readable` folders can be opened by path but aren't searched."""

    def under_root(paths: list[str] | None) -> list[Path]:
        cleaned = ((p or "").strip().strip("/") for p in paths or [])
        return [FILES_ROOT / p for p in cleaned if p]

    return FileStoreReader(
        under_root(folders) + under_root(extra_paths), readable=under_root(also_readable)
    )


def build_global_reader() -> FileStoreReader:
    """Reader over the ENTIRE store — every top-level folder (all function
    folders + projects/ + shared/). For the cross-function executive-assistant
    agent, which reads across everything. `list_dir("")` shows the functions and
    projects/ as the top level; VCS noise is skipped."""
    roots = sorted(
        d
        for d in FILES_ROOT.iterdir()
        if d.is_dir() and d.name not in _DIR_SKIP
    )
    # Fall back to the store root if it's somehow empty, so the reader is valid.
    return FileStoreReader(roots or [FILES_ROOT])
