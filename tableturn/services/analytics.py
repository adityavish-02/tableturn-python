"""Manager dashboard analytics with optional date-range filtering."""
from collections import defaultdict
from datetime import datetime, time, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..clock import Clock, as_utc, minutes_between
from ..models import Branch, DiningTable, Party, Seating
from ..schemas import AnalyticsOut, HourBucketOut


def summary(
    session: Session,
    branch: Branch,
    clock: Clock,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
) -> AnalyticsOut:
    party_filters = [Party.branch_id == branch.id]
    seating_filters = [Seating.branch_id == branch.id]
    if from_date is not None:
        start_dt = datetime.combine(from_date.date(), time.min, tzinfo=timezone.utc)
        party_filters.append(Party.joined_at >= start_dt)
        seating_filters.append(Seating.seated_at >= start_dt)
    if to_date is not None:
        end_dt = datetime.combine(to_date.date(), time.max, tzinfo=timezone.utc)
        party_filters.append(Party.joined_at <= end_dt)
        seating_filters.append(Seating.seated_at <= end_dt)

    parties = session.scalars(select(Party).where(*party_filters)).all()
    seatings = session.scalars(select(Seating).where(*seating_filters)).all()
    tables = session.scalars(select(DiningTable).where(DiningTable.branch_id == branch.id)).all()

    waiting_parties = [p for p in parties if p.state == "waiting"]
    assigned_count = sum(1 for p in parties if p.state == "assigned")
    seated_parties = [p for p in parties if p.state == "seated"]
    served_count = sum(1 for p in parties if p.state in ("seated", "left", "cleared"))
    cleared_count = sum(1 for p in parties if p.state == "cleared")
    no_show_count = sum(1 for p in parties if p.state == "no_show")
    cancelled_count = sum(1 for p in parties if p.state == "cancelled")

    waits = [p.waited_minutes for p in parties if p.waited_minutes is not None]
    quote_deltas = [p.waited_minutes - p.quoted_minutes for p in parties if p.waited_minutes is not None]
    turns = [s.turn_minutes for s in seatings if s.turn_minutes is not None]

    now = clock.now()
    longest_wait = max((minutes_between(p.joined_at, now) for p in waiting_parties), default=None)

    occupied_tables = sum(1 for t in tables if t.current_seating_id is not None)
    total_tables = len(tables)
    total_seats = sum(t.seats for t in tables)
    seated_covers = sum(p.covers for p in seated_parties)
    occupancy_pct = round((occupied_tables / total_tables) * 100, 1) if total_tables else 0.0

    resolved_outcomes = served_count + no_show_count + cancelled_count
    no_show_rate = round((no_show_count / resolved_outcomes) * 100, 1) if resolved_outcomes else 0.0

    by_hour: dict[int, dict[str, int]] = defaultdict(lambda: {"parties": 0, "covers": 0})
    for p in parties:
        hr = as_utc(p.joined_at).hour
        by_hour[hr]["parties"] += 1
        by_hour[hr]["covers"] += p.covers
    busiest = [
        HourBucketOut(hour=h, label=f"{h:02d}:00", parties=d["parties"], covers=d["covers"])
        for h, d in sorted(by_hour.items())
    ]

    return AnalyticsOut(
        parties_total=len(parties),
        waiting_count=len(waiting_parties),
        assigned_count=assigned_count,
        seated_count=len(seated_parties),
        parties_served=served_count,
        cleared_count=cleared_count,
        no_show_count=no_show_count,
        cancelled_count=cancelled_count,
        no_show_rate_pct=no_show_rate,
        avg_wait_minutes=round(sum(waits) / len(waits), 1) if waits else None,
        avg_quote_delta_minutes=round(sum(quote_deltas) / len(quote_deltas), 1) if quote_deltas else None,
        longest_current_wait_minutes=longest_wait,
        avg_turn_minutes=round(sum(turns) / len(turns), 1) if turns else None,
        occupied_tables=occupied_tables,
        total_tables=total_tables,
        occupancy_pct=occupancy_pct,
        seated_covers=seated_covers,
        total_seats=total_seats,
        busiest_hours=busiest,
    )
