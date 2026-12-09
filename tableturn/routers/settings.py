from fastapi import APIRouter

from ..db import ping
from ..handlers import VALIDATION_RESPONSE
from ..schemas import HealthOut, SettingsOut, SettingsPatchIn
from ..services.seed import BRANCH
from ..services.settings import get_settings_out, update_settings
from ..services.tables import get_branch
from . import ClockDep, SessionDep, SettingsDep

router = APIRouter(tags=["settings"])


@router.get("/settings", response_model=SettingsOut, summary="The rules in force")
def get_settings_(session: SessionDep, settings: SettingsDep) -> SettingsOut:
    branch = get_branch(session, BRANCH[0])
    return get_settings_out(session, branch, settings)


@router.patch(
    "/settings",
    response_model=SettingsOut,
    summary="Update runtime wait-quote and table-upgrade configuration",
    responses=VALIDATION_RESPONSE,
)
def patch_settings(
    body: SettingsPatchIn,
    session: SessionDep,
    clock: ClockDep,
    settings: SettingsDep,
) -> SettingsOut:
    branch = get_branch(session, BRANCH[0])
    return update_settings(session, branch, body, clock, settings)


@router.get(
    "/healthz",
    response_model=HealthOut,
    summary="Is the app up and can it reach its database",
)
def health(session: SessionDep) -> HealthOut:
    ping(session)
    return HealthOut(status="ok")
