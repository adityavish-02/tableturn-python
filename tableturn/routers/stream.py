import asyncio
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse

from ..errors import Forbidden, NoSuchParty, RateLimited, Unauthorized
from ..handlers import responses
from ..rate_limit import enforce_rate_limit
from ..services import parties
from ..services.realtime import RealtimeEvent, broker, format_sse
from ..services.seed import BRANCH
from ..services.tables import get_branch
from . import SessionDep, StreamOpsUserDep

router = APIRouter(tags=["stream"])

_HEARTBEAT_SECONDS = 15.0


def _parse_last_event_id(raw: str | None) -> int | None:
    if raw is None:
        return None
    raw = raw.strip()
    if not raw.isdigit():
        return None
    return int(raw)


async def _sse_generator(
    request: Request,
    *,
    guest_code: str | None,
    last_event_id: int | None,
) -> AsyncIterator[str]:
    sub, replay = broker.subscribe(guest_code=guest_code, last_event_id=last_event_id)
    try:
        yield ": connected\n\n"
        for msg in replay:
            chunk = _format_for_subscriber(msg, guest_code)
            if chunk:
                yield chunk

        while True:
            if await request.is_disconnected():
                break
            try:
                msg = await asyncio.wait_for(sub.queue.get(), timeout=_HEARTBEAT_SECONDS)
            except TimeoutError:
                if await request.is_disconnected():
                    break
                yield ": ping\n\n"
                continue
            chunk = _format_for_subscriber(msg, guest_code)
            if chunk:
                yield chunk
    finally:
        broker.unsubscribe(sub.sub_id)


def _format_for_subscriber(msg: RealtimeEvent, guest_code: str | None) -> str | None:
    if guest_code is None:
        return format_sse(msg.id, "floor_changed", msg.staff_payload())
    payload = msg.guest_payload(guest_code)
    if payload is None:
        return None
    return format_sse(msg.id, payload["event"], payload)


@router.get(
    "/stream/staff",
    summary="Authenticated Server-Sent Events stream for floor, waitlist, and settings updates",
    responses={
        200: {"description": "SSE stream (`text/event-stream`)"},
        **responses(
            (Unauthorized, "Missing Bearer authentication token"),
            (Forbidden, "Role 'guest' cannot access this resource"),
        ),
    },
)
async def staff_stream(
    request: Request,
    _user: StreamOpsUserDep,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    return StreamingResponse(
        _sse_generator(request, guest_code=None, last_event_id=_parse_last_event_id(last_event_id)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.get(
    "/stream/guest/{guest_code}",
    summary="Scoped Server-Sent Events stream for a single guest's party code",
    dependencies=[Depends(enforce_rate_limit("guest_stream"))],
    responses={
        200: {"description": "SSE stream (`text/event-stream`)"},
        **responses(
            (NoSuchParty, "No party found for that guest code"),
            (RateLimited, "Too many requests; please wait a moment and try again"),
        ),
    },
)
async def guest_stream(
    guest_code: str,
    request: Request,
    session: SessionDep,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    branch = get_branch(session, BRANCH[0])
    parties.get_party_by_code(session, branch, guest_code)
    clean_code = guest_code.strip().upper()
    return StreamingResponse(
        _sse_generator(request, guest_code=clean_code, last_event_id=_parse_last_event_id(last_event_id)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )
