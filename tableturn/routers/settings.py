from fastapi import APIRouter

from ..db import ping
from ..errors import Forbidden, Unauthorized
from ..handlers import VALIDATION_RESPONSE, responses
from ..schemas import HealthOut, PublicSummaryOut, ReadyOut, SettingsOut, SettingsPatchIn
from ..services import tables
from ..services.seed import BRANCH
from ..services.settings import get_settings_out, update_settings
from ..services.tables import get_branch
from . import ClockDep, ManagerUserDep, OpsUserDep, SessionDep, SettingsDep

router = APIRouter(tags=["settings"])


@router.get(
    "/public/summary",
    response_model=PublicSummaryOut,
    summary="Public non-PII floor availability summary",
)
def public_summary(session: SessionDep, clock: ClockDep) -> PublicSummaryOut:
    floor = tables.list_tables(session, BRANCH[0], None, None, clock)
    total = len(floor.tables)
    return PublicSummaryOut(
        branch=floor.branch,
        total_tables=total,
        free_tables=floor.free,
        in_use_tables=total - floor.free,
    )


@router.get(
    "/settings",
    response_model=SettingsOut,
    summary="The rules in force",
    responses=responses(
        (Unauthorized, "Missing Bearer authentication token"),
        (Forbidden, "Role 'guest' cannot access this resource"),
    ),
)
def get_settings_(session: SessionDep, settings: SettingsDep, _user: OpsUserDep) -> SettingsOut:
    branch = get_branch(session, BRANCH[0])
    return get_settings_out(session, branch, settings)


@router.patch(
    "/settings",
    response_model=SettingsOut,
    summary="Update runtime wait-quote and table-upgrade configuration (manager only)",
    responses={
        **responses(
            (Unauthorized, "Missing Bearer authentication token"),
            (Forbidden, "Role 'staff' cannot access this resource"),
        ),
        **VALIDATION_RESPONSE,
    },
)
def patch_settings(
    body: SettingsPatchIn,
    session: SessionDep,
    clock: ClockDep,
    settings: SettingsDep,
    _manager: ManagerUserDep,
) -> SettingsOut:
    branch = get_branch(session, BRANCH[0])
    return update_settings(session, branch, body, clock, settings)


@router.get("/health", response_model=HealthOut, summary="Liveness check")
def liveness() -> HealthOut:
    return HealthOut(status="ok")


@router.get("/ready", response_model=ReadyOut, summary="Readiness check including DB ping")
def readiness(session: SessionDep) -> ReadyOut:
    ping(session)
    return ReadyOut(status="ready", database="ok")


@router.get(
    "/healthz",
    response_model=HealthOut,
    summary="Is the app up and can it reach its database",
)
def health(session: SessionDep) -> HealthOut:
    ping(session)
    return HealthOut(status="ok")
