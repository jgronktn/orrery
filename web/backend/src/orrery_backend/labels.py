"""Function labels on the search index: which function a passage or saved fact
belongs to, and so whose agent runs can find it.

New entries are labeled as they're written. sync_labels() runs at startup and
fixes what predates labeling; it only touches entries that need it. A saved fact
it can't place stays unlabeled, which only the executive assistant can find.

    python -m orrery_backend.labels list                  # every saved fact + its label
    python -m orrery_backend.labels set ID engr[,ops]     # correct one
"""
from __future__ import annotations

import logging
import re
import sys

from qdrant_client import models
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from orrery_lib import docstore, kb

from .functions import DEFAULT_PROJECT_FUNCTION, FUNCTIONS
from .models import Project, Task

_log = logging.getLogger("orrery.labels")

_URL = re.compile(r"https?://\S+")


def _facts(only_unlabeled: bool = False) -> list:
    client = kb.get_client()
    if not client.collection_exists(kb.LEARNINGS_COLLECTION):
        return []
    flt = models.Filter(must=[kb.UNLABELED]) if only_unlabeled else None
    out, offset = [], None
    while True:
        points, offset = client.scroll(
            kb.LEARNINGS_COLLECTION, scroll_filter=flt, limit=256, offset=offset, with_payload=True
        )
        out += points
        if offset is None:
            return out


def _set_label(point_id: str, keys: list[str]) -> None:
    kb.get_client().set_payload(
        kb.LEARNINGS_COLLECTION, payload={"functions": keys}, points=[point_id]
    )


def _place(payload: dict, containers: list[Project]) -> set[str]:
    """The functions an old saved fact draws on, judged from what its source and
    text mention; failing that, a web source means Engineering, the only agent
    that can search the web. Errs toward fewer readers. Empty = can't tell."""
    source = str(payload.get("source", ""))
    source_words = _URL.sub(" ", source)
    prose = f"{source_words}\n{_URL.sub(' ', str(payload.get('text', '')))}"
    found = {  # a store path, e.g. "engineering/specs/x.pdf"
        f.key for f in FUNCTIONS.values()
        if re.search(rf"(?<![\w/.-]){f.folder}/", source_words)
    }
    for c in containers:
        named = c.name in prose or f"projects/{c.slug}/" in prose
        if c.kind == "project" and named:
            found.add(c.function or DEFAULT_PROJECT_FUNCTION)
        # A timeline item's source reads "<kind> · <container name>".
        elif c.function and source.endswith(f" · {c.name}"):
            found.add(c.function)
    if re.search(r"corporate|executive assistant", prose, re.IGNORECASE):
        found.add("corp")
    if not found and (_URL.search(source) or "engineering agent" in source.lower()):
        found.add("engr")
    return found


def sync_labels(db: DbSession) -> None:
    client = kb.get_client()
    containers = list(db.scalars(select(Project)))

    # File passages: a project's files carry the project's function.
    if client.collection_exists(docstore.DOCUMENTS_COLLECTION):
        for p in containers:
            if p.kind != "project":
                continue
            fn = p.function or DEFAULT_PROJECT_FUNCTION
            client.set_payload(
                docstore.DOCUMENTS_COLLECTION,
                payload={"function": fn},
                points=models.Filter(
                    must=[models.FieldCondition(key="container_id", match=models.MatchValue(value=str(p.id)))],
                    must_not=[models.FieldCondition(key="function", match=models.MatchValue(value=fn))],
                ),
            )

    # Saved facts and timeline items.
    function_of = {c.id: c.function for c in containers}
    of_task = {
        point: function_of.get(pid)
        for point, pid in db.execute(select(Task.kb_point_id, Task.project_id)).all()
        if point
    }
    placed = unplaced = 0
    for point in _facts(only_unlabeled=True):
        own = of_task.get(str(point.id))
        keys = {own} if own else _place(point.payload, containers)
        if keys:
            _set_label(point.id, sorted(keys))
            placed += 1
        else:
            unplaced += 1
    if placed or unplaced:
        _log.info("saved facts: %d labeled, %d can't be placed", placed, unplaced)


def main(argv: list[str]) -> int:
    if argv == ["list"]:
        for p in sorted(_facts(), key=lambda p: p.payload.get("functions") or []):
            label = ",".join(p.payload.get("functions") or []) or "(none)"
            text = " ".join(str(p.payload.get("text", "")).split())
            print(f"{p.id}  {label:10}  {text[:80]}  [{str(p.payload.get('source', ''))[:60]}]")
        return 0
    if len(argv) == 3 and argv[0] == "set":
        keys = sorted(set(argv[2].split(",")))
        if not set(keys) <= set(FUNCTIONS):
            print(f"unknown function; use {', '.join(FUNCTIONS)}")
            return 1
        if argv[1] not in {str(p.id) for p in _facts()}:
            print("no saved fact with that id")
            return 1
        _set_label(argv[1], keys)
        print("labeled", ",".join(keys))
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
