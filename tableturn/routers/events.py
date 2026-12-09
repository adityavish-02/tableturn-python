from datetime import datetime

from fastapi import APIRouter, Query

from ..errors import Forbidden, Unauthorized
from ..handlers import FILTER_RESPONSE, responses
from ..ids import party_internal
from ..schemas import AuditLogOut, EventKind
from ..services import events
from ..services.seed import BRANCH
from ..services.tables import get_branch
from . import ManagerUserDep, SessionDep

router = APIRouter(prefix="/events", tags=["events"])


@router.get(
    "",
    response_model=AuditLogOut,
    response_model_exclude_none=True,
    summary="Ordered, filterable, paginated append-only audit log (manager only)",
    responses={
        **responses(
            (Unauthorized, "Missing Bearer authentication token"),
            (Forbidden, "Role 'staff' cannot access this resource"),
        ),
        **FILTER_RESPONSE,
    },
)
def list_events(
    session: SessionDep,
    _manager: ManagerUserDep,
    kind: EventKind | None = None,
    party_id: str | None = None,
    actor: str | None = Query(default=None, max_length=60),
    from_date: datetime | None = Query(default=None, alias="from"),
    to_date: datetime | None = Query(default=None, alias="to"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> AuditLogOut:
    internal_pid = party_internal(party_id) if party_id else None
    if party_id and internal_pid is None:
        internal_pid = -1
    return events.list_events(
        session,
        get_branch(session, BRANCH[0]),
        kind=kind,
        party_id=internal_pid,
        actor=actor,
        from_date=from_date,
        to_date=to_date,
        limit=limit,
        offset=offset,
    )
