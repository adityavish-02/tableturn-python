"""One router per resource. Routes parse and delegate; they hold no rules. The request-scoped dependencies live
here, so nothing below the routers (services, rules, settings, db) imports FastAPI."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Header, Query, Request
from sqlalchemy.orm import Session

from ..clock import Clock, get_clock
from ..models import User
from ..services.auth import authorize_bearer
from ..settings import Settings


def get_session(request: Request) -> Iterator[Session]:
    """One session per request. Closing it rolls back whatever the request did not commit."""
    with request.app.state.sessionmaker() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


ClockDep = Annotated[Clock, Depends(get_clock)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_current_user(
    session: SessionDep,
    settings: SettingsDep,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    return authorize_bearer(session, authorization, settings)


def require_ops_user(
    session: SessionDep,
    settings: SettingsDep,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    return authorize_bearer(session, authorization, settings, allowed_roles=("host", "staff", "manager"))


def require_manager_user(
    session: SessionDep,
    settings: SettingsDep,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    return authorize_bearer(session, authorization, settings, allowed_roles=("manager",))


def require_stream_ops_user(
    session: SessionDep,
    settings: SettingsDep,
    authorization: Annotated[str | None, Header()] = None,
    token: Annotated[str | None, Query()] = None,
) -> User:
    header = authorization or (f"Bearer {token}" if token else None)
    return authorize_bearer(session, header, settings, allowed_roles=("host", "staff", "manager"))


CurrentUserDep = Annotated[User, Depends(get_current_user)]
OpsUserDep = Annotated[User, Depends(require_ops_user)]
ManagerUserDep = Annotated[User, Depends(require_manager_user)]
StreamOpsUserDep = Annotated[User, Depends(require_stream_ops_user)]
