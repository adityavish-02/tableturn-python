from fastapi import APIRouter, Query

from ..errors import NoSuchParty
from ..handlers import FILTER_RESPONSE, responses
from ..schemas import PartyListOut, PartyOut, PartyState
from ..services import parties
from ..services.seed import BRANCH
from ..services.tables import get_branch
from . import SessionDep

router = APIRouter(prefix="/parties", tags=["parties"])


@router.get(
    "",
    response_model=PartyListOut,
    response_model_exclude_none=True,
    summary="List parties for the branch, newest first",
    responses=FILTER_RESPONSE,
)
def list_parties(
    session: SessionDep,
    state: PartyState | None = None,
    search: str | None = Query(default=None, max_length=60),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> PartyListOut:
    return parties.list_parties(session, get_branch(session, BRANCH[0]), state=state, search=search, limit=limit, offset=offset)


@router.get(
    "/{party_id}",
    response_model=PartyOut,
    response_model_exclude_none=True,
    summary="One party: quote, real wait, table and every transition",
    responses=responses((NoSuchParty, "There is no party 'W999' on the Baner list")),
)
def get_party(party_id: str, session: SessionDep) -> PartyOut:
    return parties.get_party(session, get_branch(session, BRANCH[0]), party_id)
