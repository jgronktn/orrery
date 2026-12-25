"""The Parts section: search the registers and open one part. Read-only.

Access: whoever can see the Engineering function. The search is the one the agent
uses (`orrery_lib.records.find`), plus our own datasheets."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session as DbSession

from orrery_lib import docstore
from orrery_lib.records import rules, store
from orrery_lib.records.boards import components
from orrery_lib.records.audit import ERROR, WARNING, audit
from orrery_lib.records.find import find
from orrery_lib.records.review import open_points

from ..auth import current_user
from ..db import get_db
from ..functions_api import _resolve_stream
from ..models import User
from ..schemas import (
    AttentionOut,
    BoardUseOut,
    DatasheetHitOut,
    PartDetailOut,
    PartLineOut,
    PartOut,
    PartSearchOut,
)

FUNCTION = "engr"
_MIN_RELEVANCE = 0.6
_log = logging.getLogger("orrery.parts")

router = APIRouter(prefix="/api/engineering/parts", tags=["engineering"])


def _records(user: User, db: DbSession) -> store.Records | None:
    _resolve_stream(FUNCTION, user, db)
    return store.load() if store.exists() else None


def _datasheets(query: str, rec: store.Records) -> list[DatasheetHitOut]:
    """Our documents that talk about the query, with the part each belongs to.
    Best-effort: the registers still answer if the search index is down."""
    if not query.strip():
        return []
    try:
        hits = docstore.search(query, k=12, container_kind="function", function=FUNCTION)
    except Exception:  # noqa: BLE001 - optional extra
        _log.exception("datasheet search failed")
        return []
    owner = {folder: number for number, folder in rec.folders.items()}
    board_lists = {c.source for c in components(rec)}  # shown line by line instead
    best: dict[str, DatasheetHitOut] = {}
    for h in hits:
        if h.score < _MIN_RELEVANCE or h.path in best or h.path in board_lists:
            continue
        number = next((n for f, n in owner.items() if h.path.startswith(f + "/")), None)
        best[h.path] = DatasheetHitOut(
            path=h.path, name=h.path.rsplit("/", 1)[-1], part_number=number, snippet=h.text[:240]
        )
    return list(best.values())[:8]


@router.get("", response_model=PartSearchOut)
def search_parts(
    q: str = Query("", max_length=200),
    part_class: str | None = None,
    part_status: str | None = Query(None, alias="status"),
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
) -> PartSearchOut:
    """Parts matching `q`, best first; every part when `q` is empty."""
    rec = _records(user, db)
    if rec is None:
        return PartSearchOut(ready=False)
    found = find(rec, q, part_class=part_class, status=part_status, limit=500 if not q.strip() else 40)
    return PartSearchOut(
        ready=True,
        total=len(rec.parts),
        parts=[PartOut(**h.part, used_in=h.used_in) for h in found.parts],
        on_boards=[
            BoardUseOut(
                board=c.board, board_rev=c.board_rev, refs=c.refs, value=c.value,
                manufacturer=c.manufacturer, mpn=c.mpn, supplier_number=c.supplier_number,
                footprint=c.footprint, qty=c.qty, path=c.source,
            )
            for c in (h.component for h in found.on_boards)
        ],
        datasheets=_datasheets(q, rec) if part_class is None and part_status is None else [],
    )


@router.get("/attention", response_model=list[AttentionOut])
def needs_attention(
    user: User = Depends(current_user), db: DbSession = Depends(get_db)
) -> list[AttentionOut]:
    """What the checks find, part by part, errors first."""
    rec = _records(user, db)
    if rec is None:
        return []
    by_part: dict[str, AttentionOut] = {}
    for f in audit(rec):
        if f.severity not in (ERROR, WARNING):
            continue
        n = f.parts[0] if f.parts else ""
        entry = by_part.setdefault(n, AttentionOut(
            part_number=n, description=rec.by_number.get(n, {}).get("description", ""), points=[]))
        entry.points.append(_point(f.message, n, entry.description))
    return list(by_part.values())


def _point(message: str, number: str, description: str) -> str:
    """A finding as it reads under the part's own name."""
    for name in (f"{number} ({description})", number):
        if number and message.startswith(name):
            message = message[len(name):].lstrip(": ")
            break
    return message[:1].upper() + message[1:]


@router.get("/{part_number}", response_model=PartDetailOut)
def get_part(
    part_number: str,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
) -> PartDetailOut:
    rec = _records(user, db)
    part = rec.by_number.get(part_number) if rec else None
    if rec is None or part is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such part in the register")

    def named(number: str, line: dict) -> PartLineOut:
        other = rec.by_number.get(number, {})
        return PartLineOut(
            part_number=number, description=other.get("description", ""),
            rev=other.get("rev", ""), item=line["item"], qty=line["qty"], unit=line["unit"],
            estimate=line["estimate"],
        )

    used_in = [named(line["parent"], line) for line in rec.used_in(part_number)]
    return PartDetailOut(
        **part,
        used_in=sorted({u.part_number for u in used_in}),
        class_name=rules.CLASSES[rules.class_of(part_number)].name
        if rules.class_of(part_number) in rules.CLASSES else "",
        bom=[named(line["child"], line) for line in rec.lines_of(part_number)],
        parents=used_in,
        sources=rec.sources_of(part_number),
        history=rec.history_of(part_number),
        files=[{"path": f.path, "name": f.name, "archived": f.archived} for f in rec.files(part_number)],
        live_folder=rec.folders.get(part_number),
        open_points=[_point(m, part_number, part["description"]) for m in open_points(rec, part_number)],
        on_hand=rec.stock_of(part_number),
        bought_ahead=[c for c in rec.components if c["board"] == part_number],
    )
