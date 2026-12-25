"""Load the registers and the part folders. Read-only.

Registers are loaded fresh on every call: they are small, and an answer must never
come from an old copy. Only the backend writes them (`orrery_backend.engineering`)."""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from .. import filestore
from . import rules

ENGINEERING = "engineering"
INDEX_DIR = f"{ENGINEERING}/00_index"
PARTS_DIR = f"{ENGINEERING}/01_parts"

# Register → (file name, columns).
REGISTERS: dict[str, tuple[str, tuple[str, ...]]] = {
    "parts": ("REG-SYS-001_parts-master.csv", (
        "part_number", "description", "rev", "print_iteration", "make_buy", "status",
        "material_spec", "manufacturer", "manufacturer_pn", "folder", "notes", "checked")),
    "sources": ("REG-SYS-001_sources.csv", (
        "part_number", "supplier", "supplier_order_number", "link", "pack_price", "pack_qty",
        "unit_price", "minimum_order", "lead_time", "preferred", "last_checked")),
    "history": ("REG-SYS-001_rev-history.csv", (
        "date", "part_number", "from_rev", "to_rev", "what_changed", "why", "first_build_used")),
    "bom": ("REG-SYS-001_bom-lines.csv", ("parent", "item", "child", "qty", "unit", "notes")),
    "documents": ("REG-SYS-002_document-register.csv", (
        "number", "title", "rev", "status", "location", "notes")),
    "document_history": ("REG-SYS-002_document-history.csv", (
        "date", "number", "from_rev", "to_rev", "what_changed", "why")),
}
# Added after the first registers were made; blank until something fills them.
_LATER_COLUMNS = {"checked"}  # parts: the day a person last confirmed the record

EXPORTS_DIR = f"{INDEX_DIR}/exports"
_BUILDS_DIR = f"{ENGINEERING}/02_builds"

# How the import marks a BOM line that the drawing names differently.
DRAWING_SAYS = "Drawing says"


def is_record_file(path: str) -> bool:
    """A register or build record (store-relative path). These are looked up, never
    put in the semantic search index, where an old number could pass for a fact."""
    return path.startswith((f"{INDEX_DIR}/", f"{_BUILDS_DIR}/"))


def protected_reason(path: str) -> str | None:
    """Why nobody may change this file or folder by hand (admins included), or None.
    For a folder: because of what it holds."""
    path = path.strip("/")
    registers = {f"{INDEX_DIR}/{name}" for name, _ in REGISTERS.values()}
    class_folders = {f"{PARTS_DIR}/{c.folder}" for c in rules.CLASSES.values()}
    if path in registers:
        return "The registers are changed by asking the engineering agent, not by hand."
    if path == EXPORTS_DIR or path.startswith(f"{EXPORTS_DIR}/"):
        return "The files in exports are made from the registers, so changes there would be lost."
    if path.startswith(f"{_BUILDS_DIR}/") and "release-package" in path.split("/"):
        return "A release package is frozen."
    if path in class_folders or any(held.startswith(f"{path}/") for held in (*registers, *class_folders)):
        return "That folder holds the engineering registers or part folders."
    return None


class NoRegisters(RuntimeError):
    """The registers haven't been set up in this store."""

    def __init__(self) -> None:
        super().__init__("the part registers haven't been imported into Orrery yet")


# <number>[_-]<rev or print iteration>_<name>.<ext>; both separators occur in our files.
_FILE = re.compile(
    r"(?P<number>\d{3}-\d{5,})[_-]"
    r"(?:(?P<rev>X\d+|[A-Z](?=[._])|v\d+(?:\.\d+)+)(?:\.(?P<print>\d+))?_)?"
    r"(?P<name>.*)"
)


@dataclass(frozen=True)
class PartFile:
    path: str  # relative to the store root
    name: str
    number: str | None  # the part number its name starts with
    rev: str | None
    print_iteration: str | None  # e.g. X1.2, when the name carries one
    archived: bool
    label: str = ""  # the rest of the name, after the number and rev

    @property
    def ext(self) -> str:
        return self.name.rsplit(".", 1)[-1].lower() if "." in self.name else ""


def parse_file(path: str, *, archived: bool = False) -> PartFile:
    name = path.rsplit("/", 1)[-1]
    m = _FILE.match(name)
    rev = m["rev"] if m else None
    return PartFile(
        path=path, name=name, number=m["number"] if m else None, rev=rev,
        print_iteration=f"{rev}.{m['print']}" if m and m["print"] else None, archived=archived,
        label=m["name"] if m else name,
    )


@dataclass
class Records:
    root: Path
    parts: list[dict]
    sources: list[dict]
    history: list[dict]
    bom: list[dict] = field(default_factory=list)
    documents: list[dict] = field(default_factory=list)
    document_history: list[dict] = field(default_factory=list)
    # (register, line number) of cells with stray spaces or blank lines.
    untidy: list[tuple[str, int]] = field(default_factory=list)

    @cached_property
    def by_number(self) -> dict[str, dict]:
        return {p["part_number"]: p for p in self.parts}

    @cached_property
    def folders(self) -> dict[str, str]:
        """Part number → its folder on disk (store-relative). The disk decides;
        the register's folder column is only checked against it."""
        found: dict[str, str] = {}
        base = self.root / PARTS_DIR
        for p in sorted(base.glob("*/*")) if base.is_dir() else []:
            number = p.name[:9]
            if p.is_dir() and re.fullmatch(r"\d{3}-\d{5}", number) and not p.name[9:10].isdigit():
                found.setdefault(number, str(p.relative_to(self.root)))
        return found

    @property
    def taken(self) -> set[str]:
        """Every part number in use, whether or not both sides know about it."""
        return set(self.by_number) | set(self.folders)

    def files(self, part_number: str) -> list[PartFile]:
        folder = self.folders.get(part_number)
        if folder is None:
            return []
        base = self.root / folder
        return [
            parse_file(
                str(p.relative_to(self.root)), archived="archive" in p.relative_to(base).parts[:-1]
            )
            for p in sorted(base.rglob("*"))
            if p.is_file() and p.name not in (".gitkeep", ".DS_Store")
        ]

    def drawing_of(self, part_number: str) -> PartFile | None:
        """The part's current drawing source: its highest rev outside archive/. A
        corrected drawing uploaded under the same name is kept as a second copy, so
        the newest one wins."""
        drawings = [f for f in self.files(part_number)
                    if f.ext == "pptx" and not f.archived and f.number == part_number]
        return max(drawings, default=None, key=lambda f: (
            rules.rev_key(f.rev or "X0") or (0, 0), (self.root / f.path).stat().st_mtime))

    def lines_of(self, parent: str) -> list[dict]:
        return [line for line in self.bom if line["parent"] == parent]

    def used_in(self, child: str) -> list[dict]:
        return [line for line in self.bom if line["child"] == child]

    def sources_of(self, part_number: str) -> list[dict]:
        return [s for s in self.sources if s["part_number"] == part_number]

    def history_of(self, part_number: str) -> list[dict]:
        return [h for h in self.history if h["part_number"] == part_number]

    def tree(self, parent: str) -> list[dict]:
        """The full indented BOM: every line below `parent`, with its level."""
        out: list[dict] = []

        def walk(number: str, level: int, trail: tuple[str, ...]) -> None:
            for line in self.lines_of(number):
                child = line["child"]
                part = self.by_number.get(child, {})
                out.append({
                    "level": level, "item": line["item"], "part_number": child,
                    "description": part.get("description", ""), "rev": part.get("rev", ""),
                    "qty": line["qty"], "unit": line["unit"], "notes": line["notes"],
                })
                if child not in trail:  # a loop is reported by the audit, not followed
                    walk(child, level + 1, (*trail, child))

        walk(parent, 1, (parent,))
        return out

    def top_items(self, part_number: str) -> list[str]:
        """The outermost assemblies this part ends up in."""
        tops: set[str] = set()
        seen: set[str] = set()

        def climb(number: str) -> None:
            if number in seen:
                return
            seen.add(number)
            parents = {line["parent"] for line in self.used_in(number)}
            if not parents and number != part_number:
                tops.add(number)
            for p in parents:
                climb(p)

        climb(part_number)
        return sorted(tops)


def _read(path: Path, columns: tuple[str, ...]) -> tuple[list[dict], list[int]]:
    """Rows with exactly `columns`, values trimmed; plus the untidy line numbers."""
    rows: list[dict] = []
    untidy: list[int] = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in columns if c not in (reader.fieldnames or []) and c not in _LATER_COLUMNS]
        if missing:
            raise ValueError(f"{path.name} is missing the column(s) {', '.join(missing)}")
        for raw in reader:
            row = {c: (raw.get(c) or "").strip() for c in columns}
            if any(row[c] != (raw.get(c) or "") for c in columns) or not any(row.values()):
                untidy.append(reader.line_num)
            if any(row.values()):
                rows.append(row)
    return rows, untidy


def as_csv(register: str, rows: list[dict]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, REGISTERS[register][1], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def exists(root: Path | None = None) -> bool:
    return ((root or filestore.FILES_ROOT) / INDEX_DIR / REGISTERS["parts"][0]).is_file()


def load(root: Path | None = None) -> Records:
    """The registers as they are now. A register that isn't there yet is empty,
    except the parts master, without which there is nothing to look up."""
    root = root or filestore.FILES_ROOT
    if not exists(root):
        raise NoRegisters
    tables: dict[str, list[dict]] = {}
    untidy: list[tuple[str, int]] = []
    for key, (filename, columns) in REGISTERS.items():
        path = root / INDEX_DIR / filename
        tables[key], bad = _read(path, columns) if path.is_file() else ([], [])
        untidy += [(key, n) for n in bad]
    return Records(root=root, untidy=untidy, **tables)
