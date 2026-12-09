"""One party — what they were quoted, what they waited, where they sat, and every transition."""
import json
from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..clock import as_utc
from ..errors import NoSuchParty
from ..ids import party_internal, party_public
from ..models import Branch, DiningTable, Event, Party, Seating
from ..schemas import EventOut, PartyListOut, PartyOut, PartyState


def _build_party_out(
    party: Party,
    table_no: str | None,
    events: list[Event],
    queue_position: int | None = None,
) -> PartyOut:
    return PartyOut(
        party_id=party_public(party.id),
        name=party.name,
        covers=party.covers,
        state=party.state,
        position=party.position,
        queue_position=queue_position,
        joined_at=as_utc(party.joined_at),
        quoted_minutes=party.quoted_minutes,
        quoted_at=as_utc(party.quoted_at),
        waited_minutes=party.waited_minutes,
        table=table_no,
        events=[EventOut(at=as_utc(e.at), kind=e.kind, **json.loads(e.data)) for e in events],
    )


def get_party(session: Session, branch: Branch, public_id: str) -> PartyOut:
    internal = party_internal(public_id)
    party = session.get(Party, internal) if internal is not None else None
    if party is None or party.branch_id != branch.id:
        raise NoSuchParty(f"There is no party {public_id!r} on the {branch.code} list")
    seating = session.scalar(select(Seating).where(Seating.party_id == party.id).order_by(Seating.id.desc()).limit(1))
    table_no = session.get(DiningTable, seating.table_id).no if seating is not None else None
    rows = session.scalars(select(Event).where(Event.party_id == party.id).order_by(Event.at, Event.id)).all()
    queue_position = None
    if party.state == "waiting":
        ahead = session.scalar(
            select(func.count())
            .select_from(Party)
            .where(
                Party.branch_id == branch.id,
                Party.state == "waiting",
                (Party.joined_at < party.joined_at)
                | ((Party.joined_at == party.joined_at) & (Party.id <= party.id)),
            )
        )
        queue_position = int(ahead or 1)
    return _build_party_out(party, table_no, rows, queue_position=queue_position)


def list_parties(
    session: Session,
    branch: Branch,
    state: PartyState | None = None,
    search: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> PartyListOut:
    """List branch parties newest first, with batched seating/table/event lookups (no N+1 queries)."""
    base = select(Party).where(Party.branch_id == branch.id)
    count_q = select(func.count()).select_from(Party).where(Party.branch_id == branch.id)
    if state is not None:
        base = base.where(Party.state == state)
        count_q = count_q.where(Party.state == state)
    if search:
        term = f"%{search.strip()}%"
        base = base.where(Party.name.ilike(term))
        count_q = count_q.where(Party.name.ilike(term))

    total = int(session.scalar(count_q) or 0)
    parties = session.scalars(base.order_by(Party.id.desc()).offset(offset).limit(limit)).all()
    if not parties:
        return PartyListOut(parties=[], total=total)

    party_ids = [p.id for p in parties]

    # Live queue position for waiting parties
    waiting_ids = session.scalars(
        select(Party.id)
        .where(Party.branch_id == branch.id, Party.state == "waiting")
        .order_by(Party.joined_at, Party.id)
    ).all()
    waiting_rank = {pid: idx + 1 for idx, pid in enumerate(waiting_ids)}

    # Latest seating + table number per party
    seatings = session.scalars(
        select(Seating).where(Seating.party_id.in_(party_ids)).order_by(Seating.id.asc())
    ).all()
    latest_seating: dict[int, Seating] = {}
    for s in seatings:
        latest_seating[s.party_id] = s
    table_ids = {s.table_id for s in latest_seating.values()}
    table_map: dict[int, str] = {}
    if table_ids:
        for t in session.scalars(select(DiningTable).where(DiningTable.id.in_(table_ids))):
            table_map[t.id] = t.no

    # Events grouped by party
    events_by_party: dict[int, list[Event]] = defaultdict(list)
    for ev in session.scalars(
        select(Event).where(Event.party_id.in_(party_ids)).order_by(Event.at, Event.id)
    ):
        events_by_party[ev.party_id].append(ev)

    out = [
        _build_party_out(
            p,
            table_map.get(latest_seating[p.id].table_id) if p.id in latest_seating else None,
            events_by_party[p.id],
            queue_position=waiting_rank.get(p.id),
        )
        for p in parties
    ]
    return PartyListOut(parties=out, total=total)
