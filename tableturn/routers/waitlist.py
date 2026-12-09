from fastapi import APIRouter, Response

from ..errors import Forbidden, PartyTooBig, Unauthorized
from ..handlers import VALIDATION_RESPONSE, responses
from ..ids import party_public
from ..schemas import JoinIn, JoinOut
from ..services import waitlist
from ..services.seed import BRANCH
from ..services.tables import get_branch
from . import ClockDep, OpsUserDep, SessionDep, SettingsDep

router = APIRouter(prefix="/waitlist", tags=["waitlist"])


@router.post(
    "",
    response_model=JoinOut,
    response_model_exclude_none=True,
    status_code=201,
    summary="A party joins the list and is quoted a wait",
    responses={
        201: {
            "description": "On the list",
            "headers": {
                "Location": {
                    "schema": {"type": "string"},
                    "description": "Where the party can be read: /parties/{party_id}",
                }
            },
        },
        **responses(
            (PartyTooBig, "No table in Baner seats 9; the largest seats 6", {"max_covers": 6}),
            (Unauthorized, "Missing Bearer authentication token"),
            (Forbidden, "Role 'guest' cannot access this resource"),
        ),
        **VALIDATION_RESPONSE,
    },
)
def join(
    body: JoinIn,
    response: Response,
    session: SessionDep,
    clock: ClockDep,
    settings: SettingsDep,
    user: OpsUserDep,
) -> JoinOut:
    branch = get_branch(session, BRANCH[0])
    party = waitlist.join(
        session, branch, body.name, body.covers, body.phone, clock, settings, notes=body.notes, actor=user.username
    )
    out = JoinOut(
        party_id=party_public(party.id),
        guest_code=party.guest_code,
        name=party.name,
        covers=party.covers,
        notes=party.notes,
        position=party.position,
        joined_at=party.joined_at,
        quoted_minutes=party.quoted_minutes,
        quoted_at=party.quoted_at,
    )
    response.headers["Location"] = f"/parties/{out.party_id}"
    return out
