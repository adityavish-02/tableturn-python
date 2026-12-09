from fastapi import APIRouter, Query

from ..errors import Forbidden, InvalidTransition, NoSuchParty, PartyTooBig, Unauthorized
from ..handlers import FILTER_RESPONSE, VALIDATION_RESPONSE, responses
from ..schemas import PartyListOut, PartyOut, PartyPatchIn, PartyState
from ..services import parties
from ..services.seed import BRANCH
from ..services.tables import get_branch
from . import ClockDep, OpsUserDep, SessionDep, SettingsDep

router = APIRouter(prefix="/parties", tags=["parties"])

_AUTH_ERRORS = (
    (Unauthorized, "Missing Bearer authentication token"),
    (Forbidden, "Role 'guest' cannot access this resource"),
)


@router.get(
    "",
    response_model=PartyListOut,
    response_model_exclude_none=True,
    summary="List parties for the branch, newest first",
    responses={**responses(*_AUTH_ERRORS), **FILTER_RESPONSE},
)
def list_parties(
    session: SessionDep,
    _user: OpsUserDep,
    state: PartyState | None = None,
    search: str | None = Query(default=None, max_length=60),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> PartyListOut:
    return parties.list_parties(
        session, get_branch(session, BRANCH[0]), state=state, search=search, limit=limit, offset=offset
    )


@router.get(
    "/{party_id}",
    response_model=PartyOut,
    response_model_exclude_none=True,
    summary="One party: quote, real wait, table and every transition",
    responses=responses((NoSuchParty, "There is no party 'W999' on the Baner list"), *_AUTH_ERRORS),
)
def get_party(party_id: str, session: SessionDep, _user: OpsUserDep) -> PartyOut:
    return parties.get_party(session, get_branch(session, BRANCH[0]), party_id)


@router.patch(
    "/{party_id}",
    response_model=PartyOut,
    response_model_exclude_none=True,
    summary="Edit a waiting party's name, covers, phone, or notes",
    responses={
        **responses(
            (NoSuchParty, "There is no party 'W999' on the Baner list"),
            (InvalidTransition, "Cannot edit W001 while in state seated"),
            (PartyTooBig, "No table in Baner seats 9; the largest seats 6", {"max_covers": 6}),
            *_AUTH_ERRORS,
        ),
        **VALIDATION_RESPONSE,
    },
)
def edit_party(
    party_id: str,
    body: PartyPatchIn,
    session: SessionDep,
    clock: ClockDep,
    settings: SettingsDep,
    user: OpsUserDep,
) -> PartyOut:
    return parties.edit_party(
        session, get_branch(session, BRANCH[0]), party_id, body, clock, settings, actor=user.username
    )


@router.post(
    "/{party_id}/cancel",
    response_model=PartyOut,
    response_model_exclude_none=True,
    summary="Remove a waiting or assigned party from the queue",
    responses=responses(
        (NoSuchParty, "There is no party 'W999' on the Baner list"),
        (InvalidTransition, "Cannot remove W001 from the queue in state seated"),
        *_AUTH_ERRORS,
    ),
)
def cancel_party(party_id: str, session: SessionDep, clock: ClockDep, user: OpsUserDep) -> PartyOut:
    return parties.cancel_party(session, get_branch(session, BRANCH[0]), party_id, clock, actor=user.username)


@router.post(
    "/{party_id}/no-show",
    response_model=PartyOut,
    response_model_exclude_none=True,
    summary="Mark a waiting or assigned party as a no-show",
    responses=responses(
        (NoSuchParty, "There is no party 'W999' on the Baner list"),
        (InvalidTransition, "Cannot mark W001 as no-show in state seated"),
        *_AUTH_ERRORS,
    ),
)
def mark_no_show(party_id: str, session: SessionDep, clock: ClockDep, user: OpsUserDep) -> PartyOut:
    return parties.mark_no_show(session, get_branch(session, BRANCH[0]), party_id, clock, actor=user.username)
