"""Tables. A dining table's state is derived from its current seating; there is deliberately no `state`
column on tables. Turn time and the real wait are stamped once and never recomputed."""

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Branch(Base):
    __tablename__ = "branches"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True)
    name: Mapped[str] = mapped_column(String(80))


class BranchConfig(Base):
    __tablename__ = "branch_configs"
    id: Mapped[int] = mapped_column(primary_key=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), unique=True)
    default_quote_minutes: Mapped[int] = mapped_column(Integer)
    small_party_upgrade: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(40), unique=True)
    display_name: Mapped[str] = mapped_column(String(80))
    role: Mapped[str] = mapped_column(String(16))  # host | staff | manager
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class DiningTable(Base):
    __tablename__ = "tables"
    id: Mapped[int] = mapped_column(primary_key=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"))
    no: Mapped[str] = mapped_column(String(8))
    seats: Mapped[int] = mapped_column(Integer)  # 2 | 4 | 6
    section: Mapped[str] = mapped_column(String(16))  # Window | Garden | Indoor
    current_seating_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)


class Party(Base):
    __tablename__ = "parties"
    id: Mapped[int] = mapped_column(primary_key=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"))
    name: Mapped[str] = mapped_column(String(60))
    covers: Mapped[int] = mapped_column(Integer)
    phone: Mapped[str | None] = mapped_column(String(16), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(200), nullable=True)
    guest_code: Mapped[str] = mapped_column(String(16), unique=True)
    state: Mapped[str] = mapped_column(String(12))
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    position: Mapped[int] = mapped_column(Integer)
    quoted_minutes: Mapped[int] = mapped_column(Integer)
    quoted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    waited_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)


class Seating(Base):
    __tablename__ = "seatings"
    id: Mapped[int] = mapped_column(primary_key=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"))
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"))
    table_id: Mapped[int] = mapped_column(ForeignKey("tables.id"))
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    seated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    turn_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Event(Base):
    """One row per transition, written in the same transaction as the change. Insert only: services/events.py
    writes it with a Core INSERT and this class is used for reads, so no code path updates a row; the database
    triggers in db.py refuse UPDATE and DELETE outright."""

    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"))
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"))
    seating_id: Mapped[int | None] = mapped_column(ForeignKey("seatings.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(16))
    actor: Mapped[str] = mapped_column(String(60), default="system")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    data: Mapped[str] = mapped_column(Text, default="{}")
