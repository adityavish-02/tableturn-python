"""Assign a table, seat a party, let it leave, clear the table.
Every refusal is raised here, never in a route; every change and its event are one atomic transaction
protected by optimistic concurrency checks on DiningTable.version and Party.version."""

from typing import Any, cast

from sqlalchemy import CursorResult, select, update
from sqlalchemy.orm import Session

from ..clock import Clock, minutes_between
from ..errors import (
    AlreadyCleared,
    AlreadyLeft,
    AlreadySeated,
    ConcurrentModification,
    InvalidTransition,
    NoSuchParty,
    NoSuchSeating,
    NoSuchTable,
    NotLeftYet,
    NotSeatedYet,
    Overtaking,
    TableNotCleared,
    TableTooSmall,
)
from ..ids import party_internal, party_public, seating_internal
from ..models import Branch, DiningTable, Party, Seating
from ..settings import Settings
from . import events
from .realtime import broker
from .settings import get_config


def _party(session: Session, branch: Branch, public_id: str) -> Party:
    internal = party_internal(public_id)
    party = session.get(Party, internal) if internal is not None else None
    if party is None or party.branch_id != branch.id:
        raise NoSuchParty(f"There is no party {public_id!r} on the {branch.code} list")
    return party


def _table(session: Session, branch: Branch, no: str) -> DiningTable:
    table = session.scalar(select(DiningTable).where(DiningTable.branch_id == branch.id, DiningTable.no == no))
    if table is None:
        raise NoSuchTable(f"There is no table {no!r} in branch {branch.code}")
    return table


def _seating(session: Session, branch: Branch, public_id: str) -> Seating:
    internal = seating_internal(public_id)
    seating = session.get(Seating, internal) if internal is not None else None
    if seating is None or seating.branch_id != branch.id:
        raise NoSuchSeating(f"There is no seating {public_id!r}")
    return seating


def check_upgrade(session: Session, party: Party, table: DiningTable, upgrade_mode: str) -> None:
    if table.seats <= party.covers or upgrade_mode == "always":
        return
    if upgrade_mode == "never":
        raise Overtaking(
            f"{party_public(party.id)} ({party.covers}) may not take {table.no} ({table.seats} seats): "
            f"smaller parties never take a larger table"
        )

    larger = session.scalar(
        select(Party)
        .where(
            Party.branch_id == party.branch_id,
            Party.state == "waiting",
            Party.id != party.id,
            Party.covers > party.covers,
            Party.covers <= table.seats,
        )
        .order_by(Party.joined_at, Party.id)
        .limit(1)
    )
    if larger is not None:
        raise Overtaking(
            f"{party_public(larger.id)} ({larger.covers}) is waiting and fits {table.no}; seat them first",
            must_seat_first=party_public(larger.id),
        )


def _validate_can_take_table(
    session: Session,
    branch: Branch,
    party: Party,
    table: DiningTable,
    settings: Settings,
) -> None:
    if party.state != "waiting":
        raise AlreadySeated(f"{party_public(party.id)} is already seated (state {party.state})")
    if table.current_seating_id is not None:
        current = session.get(Seating, table.current_seating_id)
        assert current is not None
        if current.seated_at is None:
            raise TableNotCleared(f"{table.no} is already assigned to {party_public(current.party_id)}")
        if current.left_at is None:
            raise TableNotCleared(f"{table.no} is occupied by {party_public(current.party_id)}")
        raise TableNotCleared(f"{table.no} has not been cleared since {party_public(current.party_id)} left")
    if table.seats < party.covers:
        raise TableTooSmall(f"{table.no} seats {table.seats}; the party has {party.covers} covers")
    cfg = get_config(session, branch, settings)
    check_upgrade(session, party, table, cfg.small_party_upgrade)


def _claim_table_and_party(
    session: Session,
    table: DiningTable,
    party: Party,
    seating_id: int,
    new_party_state: str,
    waited_minutes: int | None,
) -> None:
    t_res = cast(
        CursorResult[Any],
        session.execute(
            update(DiningTable)
            .where(
                DiningTable.id == table.id,
                DiningTable.version == table.version,
                DiningTable.current_seating_id.is_(None),
            )
            .values(current_seating_id=seating_id, version=table.version + 1)
        ),
    )
    if t_res.rowcount != 1:
        session.rollback()
        raise ConcurrentModification(f"Table {table.no} was modified concurrently; please retry")

    p_values: dict[str, Any] = {"state": new_party_state, "version": party.version + 1}
    if waited_minutes is not None:
        p_values["waited_minutes"] = waited_minutes
    p_res = cast(
        CursorResult[Any],
        session.execute(
            update(Party)
            .where(Party.id == party.id, Party.version == party.version, Party.state == "waiting")
            .values(**p_values)
        ),
    )
    if p_res.rowcount != 1:
        session.rollback()
        raise ConcurrentModification(f"Party {party_public(party.id)} was modified concurrently; please retry")


def assign(
    session: Session,
    branch: Branch,
    party_public_id: str,
    table_no: str,
    clock: Clock,
    settings: Settings,
    actor: str = "host",
) -> Seating:
    party = _party(session, branch, party_public_id)
    table = _table(session, branch, table_no)
    _validate_can_take_table(session, branch, party, table, settings)

    now = clock.now()
    seating = Seating(branch_id=branch.id, party_id=party.id, table_id=table.id, assigned_at=now)
    session.add(seating)
    session.flush()
    _claim_table_and_party(session, table, party, seating.id, "assigned", waited_minutes=None)
    events.record(session, branch, party.id, "assigned", now, {"table": table.no}, seating_id=seating.id, actor=actor)
    session.commit()
    session.refresh(seating)
    broker.publish(
        "assigned",
        party_id=party_public(party.id),
        guest_code=party.guest_code,
        table=table.no,
        state="assigned",
    )
    return seating


def confirm_seat(
    session: Session,
    branch: Branch,
    seating_public_id: str,
    clock: Clock,
    actor: str = "staff",
) -> tuple[Seating, DiningTable, Party]:
    seating = _seating(session, branch, seating_public_id)
    if seating.seated_at is not None:
        raise AlreadySeated(f"{seating_public_id} is already seated")
    if seating.cleared_at is not None:
        raise InvalidTransition(f"{seating_public_id} was already cancelled or cleared")
    party = session.get(Party, seating.party_id)
    assert party is not None
    if party.state != "assigned":
        raise InvalidTransition(f"{party_public(party.id)} cannot be seated from state {party.state}")
    table = session.get(DiningTable, seating.table_id)
    assert table is not None
    now = clock.now()
    waited = minutes_between(party.joined_at, now)
    seating.seated_at = now
    party.state = "seated"
    party.waited_minutes = waited
    party.version += 1
    events.record(
        session,
        branch,
        party.id,
        "seated",
        now,
        {"table": table.no, "waited_minutes": waited},
        seating_id=seating.id,
        actor=actor,
    )
    session.commit()
    broker.publish(
        "seated",
        party_id=party_public(party.id),
        guest_code=party.guest_code,
        table=table.no,
        state="seated",
    )
    return seating, table, party


def seat(
    session: Session,
    branch: Branch,
    party_public_id: str,
    table_no: str,
    clock: Clock,
    settings: Settings,
    actor: str = "host",
) -> Seating:
    party = _party(session, branch, party_public_id)
    table = _table(session, branch, table_no)
    _validate_can_take_table(session, branch, party, table, settings)

    now = clock.now()
    waited = minutes_between(party.joined_at, now)
    seating = Seating(branch_id=branch.id, party_id=party.id, table_id=table.id, assigned_at=now, seated_at=now)
    session.add(seating)
    session.flush()
    _claim_table_and_party(session, table, party, seating.id, "seated", waited_minutes=waited)
    events.record(
        session,
        branch,
        party.id,
        "seated",
        now,
        {"table": table.no, "waited_minutes": waited},
        seating_id=seating.id,
        actor=actor,
    )
    session.commit()
    session.refresh(seating)
    broker.publish(
        "seated",
        party_id=party_public(party.id),
        guest_code=party.guest_code,
        table=table.no,
        state="seated",
    )
    return seating


def leave(session: Session, branch: Branch, seating_public_id: str, clock: Clock, actor: str = "staff") -> Seating:
    seating = _seating(session, branch, seating_public_id)
    if seating.seated_at is None:
        raise NotSeatedYet(f"{seating_public_id}: the party has not been seated yet")
    if seating.left_at is not None:
        raise AlreadyLeft(f"{seating_public_id} left at {seating.left_at:%H:%M}")
    now = clock.now()
    seating.left_at = now
    party = session.get(Party, seating.party_id)
    assert party is not None
    party.state = "left"
    party.version += 1
    events.record(session, branch, seating.party_id, "left", now, seating_id=seating.id, actor=actor)
    session.commit()
    broker.publish(
        "left",
        party_id=party_public(party.id),
        guest_code=party.guest_code,
        state="left",
    )
    return seating


def clear(
    session: Session,
    branch: Branch,
    seating_public_id: str,
    clock: Clock,
    actor: str = "staff",
) -> tuple[Seating, DiningTable]:
    seating = _seating(session, branch, seating_public_id)
    if seating.left_at is None:
        raise NotLeftYet(f"{seating_public_id}: the party has not left; clear comes after leave")
    if seating.cleared_at is not None:
        raise AlreadyCleared(f"{seating_public_id} was cleared at {seating.cleared_at:%H:%M}")
    now = clock.now()
    table = session.get(DiningTable, seating.table_id)
    assert table is not None
    assert seating.seated_at is not None
    turn = minutes_between(seating.seated_at, seating.left_at)

    t_res = cast(
        CursorResult[Any],
        session.execute(
            update(DiningTable)
            .where(
                DiningTable.id == table.id,
                DiningTable.version == table.version,
                DiningTable.current_seating_id == seating.id,
            )
            .values(current_seating_id=None, cleared_at=now, version=table.version + 1)
        ),
    )
    if t_res.rowcount != 1:
        session.rollback()
        raise ConcurrentModification(f"Table {table.no} was cleared concurrently")

    seating.cleared_at = now
    seating.turn_minutes = turn
    party = session.get(Party, seating.party_id)
    assert party is not None
    party.state = "cleared"
    party.version += 1
    events.record(
        session,
        branch,
        seating.party_id,
        "cleared",
        now,
        {"turn_minutes": turn},
        seating_id=seating.id,
        actor=actor,
    )
    session.commit()
    session.refresh(table)
    broker.publish(
        "cleared",
        party_id=party_public(party.id),
        guest_code=party.guest_code,
        table=table.no,
        state="cleared",
    )
    return seating, table
