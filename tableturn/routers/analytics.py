from datetime import datetime

from fastapi import APIRouter, Query

from ..errors import Forbidden, Unauthorized
from ..handlers import FILTER_RESPONSE, responses
from ..schemas import AnalyticsOut
from ..services import analytics
from ..services.seed import BRANCH
from ..services.tables import get_branch
from . import ClockDep, ManagerUserDep, SessionDep

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get(
    "/summary",
    response_model=AnalyticsOut,
    summary="Manager dashboard metrics with optional date-range filter (manager only)",
    responses={
        **responses(
            (Unauthorized, "Missing Bearer authentication token"),
            (Forbidden, "Role 'staff' cannot access this resource"),
        ),
        **FILTER_RESPONSE,
    },
)
def get_summary(
    session: SessionDep,
    clock: ClockDep,
    _manager: ManagerUserDep,
    from_date: datetime | None = Query(default=None, alias="from"),
    to_date: datetime | None = Query(default=None, alias="to"),
) -> AnalyticsOut:
    return analytics.summary(session, get_branch(session, BRANCH[0]), clock, from_date=from_date, to_date=to_date)
