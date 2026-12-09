from datetime import datetime

from fastapi import APIRouter, Query

from ..handlers import FILTER_RESPONSE
from ..schemas import AnalyticsOut
from ..services import analytics
from ..services.seed import BRANCH
from ..services.tables import get_branch
from . import ClockDep, SessionDep

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get(
    "/summary",
    response_model=AnalyticsOut,
    summary="Manager dashboard metrics with optional date-range filter",
    responses=FILTER_RESPONSE,
)
def get_summary(
    session: SessionDep,
    clock: ClockDep,
    from_date: datetime | None = Query(default=None, alias="from"),
    to_date: datetime | None = Query(default=None, alias="to"),
) -> AnalyticsOut:
    return analytics.summary(session, get_branch(session, BRANCH[0]), clock, from_date=from_date, to_date=to_date)
