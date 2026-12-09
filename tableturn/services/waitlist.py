"""A party joins the list. Position is computed at insert; the quote is stamped from the clock; the join
and the quote are written as events in the same transaction."""

import secrets

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..clock import Clock
from ..errors import PartyTooBig
from ..ids import party_public
from ..models import Branch, Party
from ..settings import Settings
from . import events
from .realtime import broker
from .settings import get_config
from .tables import max_covers

_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def _generate_guest_code(session: Session) -> str:
    for _ in range(10):
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
        exists = session.scalar(select(Party.id).where(Party.guest_code == code).limit(1))
        if exists is None:
            return code
    return secrets.token_hex(4).upper()


def join(
    session: Session,
    branch: Branch,
    name: str,
    covers: int,
    phone: str | None,
    clock: Clock,
    settings: Settings,
    notes: str | None = None,
    actor: str = "host",
) -> Party:
    largest = max_covers(session, branch.id)
    if covers > largest:
        raise PartyTooBig(f"No table in {branch.code} seats {covers}; the largest seats {largest}", max_covers=largest)
    cfg = get_config(session, branch, settings)
    now = clock.now()
    waiting = session.scalar(
        select(func.count())
        .select_from(Party)
        .where(Party.branch_id == branch.id, Party.state.in_(["waiting", "assigned"]))
    )
    party = Party(
        branch_id=branch.id,
        name=name,
        covers=covers,
        phone=phone,
        notes=notes,
        guest_code=_generate_guest_code(session),
        state="waiting",
        joined_at=now,
        position=int(waiting or 0) + 1,
        quoted_minutes=cfg.default_quote_minutes,
        quoted_at=now,
    )
    session.add(party)
    session.flush()
    events.record(session, branch, party.id, "joined", now, {"covers": covers}, actor=actor)
    events.record(session, branch, party.id, "quoted", now, {"quoted_minutes": party.quoted_minutes}, actor=actor)
    session.commit()
    broker.publish(
        "joined",
        party_id=party_public(party.id),
        guest_code=party.guest_code,
        state=party.state,
    )
    return party
