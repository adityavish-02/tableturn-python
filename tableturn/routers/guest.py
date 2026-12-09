from fastapi import APIRouter

from ..errors import NoSuchParty
from ..handlers import responses
from ..schemas import PartyOut
from ..services import parties
from ..services.seed import BRANCH
from ..services.tables import get_branch
from . import SessionDep

router = APIRouter(prefix="/guest", tags=["guest"])


@router.get(
    "/{guest_code}",
    response_model=PartyOut,
    response_model_exclude_none=True,
    summary="Guest status lookup by unguessable party code (no account required)",
    responses=responses((NoSuchParty, "No party found for code 'ABCD1234'")),
)
def get_by_code(guest_code: str, session: SessionDep) -> PartyOut:
    return parties.get_party_by_code(session, get_branch(session, BRANCH[0]), guest_code)
