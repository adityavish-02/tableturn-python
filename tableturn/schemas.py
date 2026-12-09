"""Request and response models. Every response goes through one of these; bodies use Field constraints.
Optional fields are left out of the answer when they have no value (the routes serialise with exclude_none), so a free
table carries no party and a waiting party no table."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator

Section = Literal["Window", "Garden", "Indoor"]
TableState = Literal["free", "assigned", "seated", "uncleared"]
PartyState = Literal["waiting", "assigned", "seated", "left", "cleared", "cancelled", "no_show"]
EventKind = Literal["joined", "quoted", "assigned", "seated", "left", "cleared", "cancelled", "no_show", "edited"]
Upgrade = Literal["never", "when_nobody_larger_waits", "always"]


def _iso_z(dt: datetime) -> str:
    """SQLite hands naive datetimes back; everything stored is UTC, never local time."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


UtcZ = Annotated[datetime, PlainSerializer(_iso_z, return_type=str)]


class TableOut(BaseModel):
    no: str
    seats: int
    section: Section
    state: TableState
    party_id: str | None = None
    seating_id: str | None = None
    seated_minutes: int | None = None


class FloorOut(BaseModel):
    branch: str
    free: int
    tables: list[TableOut]


class JoinIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    covers: int = Field(ge=1, le=20)
    phone: str | None = Field(default=None, pattern=r"^\+[1-9]\d{7,14}$", description="E.164, optional")
    notes: str | None = Field(default=None, max_length=200)

    @field_validator("name")
    @classmethod
    def _strip_and_require_non_blank(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Party name must not be blank")
        return cleaned

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None


class JoinOut(BaseModel):
    party_id: str
    guest_code: str
    name: str
    covers: int
    notes: str | None = None
    position: int
    joined_at: UtcZ
    quoted_minutes: int
    quoted_at: UtcZ


class PartyPatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    covers: int | None = Field(default=None, ge=1, le=20)
    phone: str | None = Field(default=None, pattern=r"^\+[1-9]\d{7,14}$")
    notes: str | None = Field(default=None, max_length=200)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Party name must not be blank")
        return cleaned

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None


class EventOut(BaseModel):
    """One timeline row. Every fact an event can carry is declared; each kind carries only its own."""

    model_config = ConfigDict(extra="forbid")
    at: UtcZ
    kind: EventKind
    actor: str | None = None
    covers: int | None = None
    quoted_minutes: int | None = None
    table: str | None = None
    waited_minutes: int | None = None
    turn_minutes: int | None = None
    reason: str | None = None
    fields: list[str] | None = None


class PartyOut(BaseModel):
    party_id: str
    guest_code: str | None = None
    name: str
    covers: int
    notes: str | None = None
    state: PartyState
    position: int
    queue_position: int | None = None
    estimated_wait_minutes: int | None = None
    joined_at: UtcZ
    quoted_minutes: int
    quoted_at: UtcZ
    waited_minutes: int | None = None
    table: str | None = None
    seating_id: str | None = None
    events: list[EventOut]


class PartyListOut(BaseModel):
    parties: list[PartyOut]
    total: int


class AuditEventOut(BaseModel):
    id: int
    at: UtcZ
    kind: EventKind
    actor: str
    party_id: str
    party_name: str
    seating_id: str | None = None
    table: str | None = None
    details: dict = Field(default_factory=dict)


class AuditLogOut(BaseModel):
    events: list[AuditEventOut]
    total: int
    limit: int
    offset: int


class SeatIn(BaseModel):
    party_id: str = Field(min_length=2, max_length=12)
    table: str = Field(min_length=2, max_length=8)


class AssignOut(BaseModel):
    seating_id: str
    party_id: str
    table: str
    assigned_at: UtcZ


class SeatOut(BaseModel):
    seating_id: str
    party_id: str
    table: str
    seated_at: UtcZ
    waited_minutes: int


class LeaveOut(BaseModel):
    seating_id: str
    left_at: UtcZ


class ClearOut(BaseModel):
    seating_id: str
    table: str
    turn_minutes: int
    cleared_at: UtcZ


class HourBucketOut(BaseModel):
    hour: int
    label: str
    parties: int
    covers: int


class AnalyticsOut(BaseModel):
    parties_total: int
    waiting_count: int
    assigned_count: int
    seated_count: int
    parties_served: int
    cleared_count: int
    no_show_count: int
    cancelled_count: int
    no_show_rate_pct: float
    avg_wait_minutes: float | None = None
    avg_quote_delta_minutes: float | None = None
    longest_current_wait_minutes: int | None = None
    avg_turn_minutes: float | None = None
    occupied_tables: int
    total_tables: int
    occupancy_pct: float
    seated_covers: int
    total_seats: int
    busiest_hours: list[HourBucketOut]


class SettingsOut(BaseModel):
    default_quote_minutes: int
    small_party_upgrade: Upgrade
    max_covers: int


class SettingsPatchIn(BaseModel):
    default_quote_minutes: int | None = Field(default=None, ge=1, le=240)
    small_party_upgrade: Upgrade | None = None


class HealthOut(BaseModel):
    status: Literal["ok"]


Role = Literal["host", "staff", "manager"]


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=10)


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str
    role: Role
    is_active: bool


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserOut


class UserCreateIn(BaseModel):
    username: str = Field(min_length=2, max_length=40, pattern=r"^[a-z0-9_.-]+$")
    display_name: str = Field(min_length=1, max_length=80)
    role: Role
    password: str = Field(min_length=8, max_length=128)


class UserPatchIn(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


class UserListOut(BaseModel):
    users: list[UserOut]


class PublicSummaryOut(BaseModel):
    branch: str
    total_tables: int
    free_tables: int
    in_use_tables: int


class ReadyOut(BaseModel):
    status: Literal["ready"]
    database: Literal["ok"]
