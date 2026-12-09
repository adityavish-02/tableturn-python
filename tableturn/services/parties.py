"""Party reads, guest code lookup, edit, cancel, and no-show transitions."""

import json
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from typing import cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..clock import Clock, as_utc
from ..errors import InvalidTransition, NoSuchParty, PartyTooBig
from ..ids import party_internal, party_public, seating_public
from ..models import Branch, DiningTable, Event, Party, Seating
from ..schemas import EventKind, EventOut, PartyListOut, PartyOut, PartyPatchIn, PartyState
from ..settings import Settings
from . import events
from .realtime import broker
from .tables import max_covers


def _estimate_wait(session: Session, branch: Branch, party: Party, queue_position: int | None) -> int | None:
    if party.state != "waiting":
        return None
    if queue_position is None or queue_position <= 1:
        return min(party.quoted_minutes, 15)
    avg_turn = session.scalar(
        select(func.avg(Seating.turn_minutes)).where(Seating.branch_id == branch.id, Seating.turn_minutes.is_not(None))
    )
    if avg_turn is not None:
        return max(5, int(round((queue_position - 1) * max(10.0, float(avg_turn) / 4.0))))
    return party.quoted_minutes


def _build_party_out(
    party: Party,
    table_no: str | None,
    seating_id_str: str | None,
    event_rows: Sequence[Event],
    queue_position: int | None = None,
    estimated_wait_minutes: int | None = None,
) -> PartyOut:
    return PartyOut(
        party_id=party_public(party.id),
        guest_code=party.guest_code,
        name=party.name,
        covers=party.covers,
        notes=party.notes,
        state=cast(PartyState, party.state),
        position=party.position,
        queue_position=queue_position,
        estimated_wait_minutes=estimated_wait_minutes,
        joined_at=as_utc(party.joined_at),
        quoted_minutes=party.quoted_minutes,
        quoted_at=as_utc(party.quoted_at),
        waited_minutes=party.waited_minutes,
        table=table_no,
        seating_id=seating_id_str,
        events=[
            EventOut(at=as_utc(e.at), kind=cast(EventKind, e.kind), actor=e.actor, **json.loads(e.data))
            for e in event_rows
        ],
    )


def _require_party(session: Session, branch: Branch, public_id: str) -> Party:
    internal = party_internal(public_id)
    party = session.get(Party, internal) if internal is not None else None
    if party is None or party.branch_id != branch.id:
        raise NoSuchParty(f"There is no party {public_id!r} on the {branch.code} list")
    return party


def _hydrate_single(session: Session, branch: Branch, party: Party) -> PartyOut:
    seating = session.scalar(select(Seating).where(Seating.party_id == party.id).order_by(Seating.id.desc()).limit(1))
    table_no: str | None = None
    if seating is not None:
        tbl = session.get(DiningTable, seating.table_id)
        table_no = tbl.no if tbl is not None else None
    seating_id_str = seating_public(seating.id) if seating is not None else None
    rows = session.scalars(select(Event).where(Event.party_id == party.id).order_by(Event.at, Event.id)).all()
    queue_position = None
    if party.state == "waiting":
        ahead = session.scalar(
            select(func.count())
            .select_from(Party)
            .where(
                Party.branch_id == branch.id,
                Party.state == "waiting",
                (Party.joined_at < party.joined_at) | ((Party.joined_at == party.joined_at) & (Party.id <= party.id)),
            )
        )
        queue_position = int(ahead or 1)
    est = _estimate_wait(session, branch, party, queue_position)
    return _build_party_out(
        party, table_no, seating_id_str, rows, queue_position=queue_position, estimated_wait_minutes=est
    )


def get_party(session: Session, branch: Branch, public_id: str) -> PartyOut:
    party = _require_party(session, branch, public_id)
    return _hydrate_single(session, branch, party)


def get_party_by_code(session: Session, branch: Branch, guest_code: str) -> PartyOut:
    cleaned = (guest_code or "").strip().upper()
    party = session.scalar(select(Party).where(Party.branch_id == branch.id, Party.guest_code == cleaned))
    if party is None:
        raise NoSuchParty(f"No party found for code {cleaned!r}")
    return _hydrate_single(session, branch, party)


def list_parties(
    session: Session,
    branch: Branch,
    state: PartyState | None = None,
    search: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> PartyListOut:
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
    waiting_ids = session.scalars(
        select(Party.id)
        .where(Party.branch_id == branch.id, Party.state == "waiting")
        .order_by(Party.joined_at, Party.id)
    ).all()
    waiting_rank = {pid: idx + 1 for idx, pid in enumerate(waiting_ids)}

    seatings = session.scalars(select(Seating).where(Seating.party_id.in_(party_ids)).order_by(Seating.id.asc())).all()
    latest_seating: dict[int, Seating] = {}
    for s in seatings:
        latest_seating[s.party_id] = s
    table_ids = {s.table_id for s in latest_seating.values()}
    table_map: dict[int, str] = {}
    if table_ids:
        for t in session.scalars(select(DiningTable).where(DiningTable.id.in_(table_ids))):
            table_map[t.id] = t.no

    events_by_party: dict[int, list[Event]] = defaultdict(list)
    for ev in session.scalars(select(Event).where(Event.party_id.in_(party_ids)).order_by(Event.at, Event.id)):
        events_by_party[ev.party_id].append(ev)

    out = []
    for p in parties:
        latest = latest_seating.get(p.id)
        q_pos = waiting_rank.get(p.id)
        out.append(
            _build_party_out(
                p,
                table_map.get(latest.table_id) if latest is not None else None,
                seating_public(latest.id) if latest is not None else None,
                events_by_party[p.id],
                queue_position=q_pos,
                estimated_wait_minutes=_estimate_wait(session, branch, p, q_pos),
            )
        )
    return PartyListOut(parties=out, total=total)


def edit_party(
    session: Session,
    branch: Branch,
    public_id: str,
    patch: PartyPatchIn,
    clock: Clock,
    settings: Settings,
    actor: str = "host",
) -> PartyOut:
    party = _require_party(session, branch, public_id)
    if party.state != "waiting":
        raise InvalidTransition(f"Cannot edit {public_id} while in state {party.state}")
    changed_fields: list[str] = []
    if patch.name is not None and patch.name != party.name:
        party.name = patch.name
        changed_fields.append("name")
    if patch.covers is not None and patch.covers != party.covers:
        largest = max_covers(session, branch.id)
        if patch.covers > largest:
            raise PartyTooBig(
                f"No table in {branch.code} seats {patch.covers}; the largest seats {largest}",
                max_covers=largest,
            )
        party.covers = patch.covers
        changed_fields.append("covers")
    if patch.phone is not None and patch.phone != party.phone:
        party.phone = patch.phone
        changed_fields.append("phone")
    if "notes" in patch.model_fields_set and patch.notes != party.notes:
        party.notes = patch.notes
        changed_fields.append("notes")

    if changed_fields:
        party.version += 1
        events.record(session, branch, party.id, "edited", clock.now(), {"fields": changed_fields}, actor=actor)
        session.commit()
        broker.publish(
            "edited",
            party_id=party_public(party.id),
            guest_code=party.guest_code,
            state=party.state,
        )
    return _hydrate_single(session, branch, party)


def _release_assigned_if_any(session: Session, party: Party, now: datetime) -> int | None:
    if party.state != "assigned":
        return None
    seating = session.scalar(
        select(Seating)
        .where(Seating.party_id == party.id, Seating.seated_at.is_(None), Seating.cleared_at.is_(None))
        .order_by(Seating.id.desc())
    )
    if seating is None:
        return None
    table = session.get(DiningTable, seating.table_id)
    if table and table.current_seating_id == seating.id:
        table.current_seating_id = None
        table.version += 1
    seating.cleared_at = now
    return seating.id


def cancel_party(session: Session, branch: Branch, public_id: str, clock: Clock, actor: str = "host") -> PartyOut:
    party = _require_party(session, branch, public_id)
    if party.state not in ("waiting", "assigned"):
        raise InvalidTransition(f"Cannot remove {public_id} from the queue in state {party.state}")
    now = clock.now()
    seating_id = _release_assigned_if_any(session, party, now)
    party.state = "cancelled"
    party.version += 1
    events.record(
        session,
        branch,
        party.id,
        "cancelled",
        now,
        {"reason": "removed_from_queue"},
        seating_id=seating_id,
        actor=actor,
    )
    session.commit()
    broker.publish(
        "cancelled",
        party_id=party_public(party.id),
        guest_code=party.guest_code,
        state="cancelled",
    )
    return _hydrate_single(session, branch, party)


def mark_no_show(session: Session, branch: Branch, public_id: str, clock: Clock, actor: str = "host") -> PartyOut:
    party = _require_party(session, branch, public_id)
    if party.state not in ("waiting", "assigned"):
        raise InvalidTransition(f"Cannot mark {public_id} as no-show in state {party.state}")
    now = clock.now()
    seating_id = _release_assigned_if_any(session, party, now)
    party.state = "no_show"
    party.version += 1
    events.record(session, branch, party.id, "no_show", now, {"reason": "no_show"}, seating_id=seating_id, actor=actor)
    session.commit()
    broker.publish(
        "no_show",
        party_id=party_public(party.id),
        guest_code=party.guest_code,
        state="no_show",
    )
    return _hydrate_single(session, branch, party)
