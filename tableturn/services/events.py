"""Append one event row inside the caller's transaction, plus paginated audit log queries.
Ids and facts only — never the guest's phone.

The row is written with a Core INSERT and only its new id comes back: the ORM class `Event` is used for reads, so
there is no object here that could be changed and flushed as an UPDATE."""

import json
import logging
from datetime import UTC, datetime, time
from typing import cast

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from ..clock import as_utc
from ..ids import party_public, seating_public
from ..models import Branch, Event, Party
from ..schemas import AuditEventOut, AuditLogOut, EventKind

log = logging.getLogger("tableturn.events")


def record(
    session: Session,
    branch: Branch,
    party_id: int,
    kind: str,
    at: datetime,
    data: dict | None = None,
    seating_id: int | None = None,
    actor: str = "system",
) -> int:
    event_id = session.execute(
        insert(Event)
        .values(
            branch_id=branch.id,
            party_id=party_id,
            seating_id=seating_id,
            kind=kind,
            actor=actor,
            at=at,
            data=json.dumps(data or {}),
        )
        .returning(Event.id)
    ).scalar_one()
    log.info(
        "event kind=%s party_id=%s seating_id=%s branch=%s",
        kind,
        party_public(party_id),
        seating_public(seating_id) if seating_id is not None else "-",
        branch.code,
    )
    return event_id


def list_events(
    session: Session,
    branch: Branch,
    kind: EventKind | None = None,
    party_id: int | None = None,
    actor: str | None = None,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> AuditLogOut:
    filters = [Event.branch_id == branch.id]
    if kind is not None:
        filters.append(Event.kind == kind)
    if party_id is not None:
        filters.append(Event.party_id == party_id)
    if actor:
        filters.append(Event.actor.ilike(f"%{actor.strip()}%"))
    if from_date is not None:
        filters.append(Event.at >= datetime.combine(from_date.date(), time.min, tzinfo=UTC))
    if to_date is not None:
        filters.append(Event.at <= datetime.combine(to_date.date(), time.max, tzinfo=UTC))

    total = int(session.scalar(select(func.count()).select_from(Event).where(*filters)) or 0)
    rows = session.scalars(
        select(Event).where(*filters).order_by(Event.at.desc(), Event.id.desc()).offset(offset).limit(limit)
    ).all()

    party_ids = {e.party_id for e in rows}
    party_names: dict[int, str] = {}
    if party_ids:
        for p in session.scalars(select(Party).where(Party.id.in_(party_ids))):
            party_names[p.id] = p.name

    out = []
    for e in rows:
        details = json.loads(e.data or "{}")
        out.append(
            AuditEventOut(
                id=e.id,
                at=as_utc(e.at),
                kind=cast(EventKind, e.kind),
                actor=e.actor,
                party_id=party_public(e.party_id),
                party_name=party_names.get(e.party_id, ""),
                seating_id=seating_public(e.seating_id) if e.seating_id is not None else None,
                table=details.get("table"),
                details=details,
            )
        )
    return AuditLogOut(events=out, total=total, limit=limit, offset=offset)
