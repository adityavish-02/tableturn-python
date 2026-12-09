from typing import cast

from fastapi import APIRouter, Depends

from ..errors import Conflict, Forbidden, NoSuchUser, RateLimited, Unauthorized
from ..handlers import VALIDATION_RESPONSE, responses
from ..rate_limit import enforce_rate_limit
from ..schemas import LoginIn, RefreshIn, Role, TokenOut, UserCreateIn, UserListOut, UserOut, UserPatchIn
from ..services import auth
from . import CurrentUserDep, ManagerUserDep, SessionDep, SettingsDep

router = APIRouter(tags=["auth"])


@router.post(
    "/auth/login",
    response_model=TokenOut,
    summary="Sign in with username and password to receive JWT tokens",
    dependencies=[Depends(enforce_rate_limit("auth_login"))],
    responses={
        **responses(
            (Unauthorized, "Invalid username or password"),
            (RateLimited, "Too many requests; please wait a moment and try again"),
        ),
        **VALIDATION_RESPONSE,
    },
)
def login(body: LoginIn, session: SessionDep, settings: SettingsDep) -> TokenOut:
    return auth.authenticate(session, body.username, body.password, settings)


@router.post(
    "/auth/refresh",
    response_model=TokenOut,
    summary="Exchange a refresh token for a fresh access and refresh token pair",
    dependencies=[Depends(enforce_rate_limit("auth_refresh"))],
    responses={
        **responses(
            (Unauthorized, "Invalid or expired authentication token"),
            (RateLimited, "Too many requests; please wait a moment and try again"),
        ),
        **VALIDATION_RESPONSE,
    },
)
def refresh(body: RefreshIn, session: SessionDep, settings: SettingsDep) -> TokenOut:
    return auth.refresh_session(session, body.refresh_token, settings)


@router.get(
    "/auth/me",
    response_model=UserOut,
    summary="Current authenticated user profile",
    responses=responses((Unauthorized, "Missing Bearer authentication token")),
)
def me(user: CurrentUserDep) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=cast(Role, user.role),
        is_active=user.is_active,
    )


@router.get(
    "/users",
    response_model=UserListOut,
    summary="List all staff and manager accounts (manager only)",
    responses=responses(
        (Unauthorized, "Missing Bearer authentication token"),
        (Forbidden, "Role 'staff' cannot access this resource"),
    ),
)
def list_users(session: SessionDep, _manager: ManagerUserDep) -> UserListOut:
    return auth.list_users(session)


@router.post(
    "/users",
    response_model=UserOut,
    status_code=201,
    summary="Create a staff, host, or manager account (manager only)",
    responses={
        **responses(
            (Unauthorized, "Missing Bearer authentication token"),
            (Forbidden, "Role 'staff' cannot access this resource"),
            (Conflict, "Username 'alex' already exists"),
        ),
        **VALIDATION_RESPONSE,
    },
)
def create_user(body: UserCreateIn, session: SessionDep, _manager: ManagerUserDep) -> UserOut:
    return auth.create_user(session, body)


@router.patch(
    "/users/{user_id}",
    response_model=UserOut,
    summary="Update a user's role, display name, active status, or password (manager only)",
    responses={
        **responses(
            (Unauthorized, "Missing Bearer authentication token"),
            (Forbidden, "Role 'staff' cannot access this resource"),
            (NoSuchUser, "There is no user #99"),
        ),
        **VALIDATION_RESPONSE,
    },
)
def update_user(user_id: int, body: UserPatchIn, session: SessionDep, _manager: ManagerUserDep) -> UserOut:
    return auth.update_user(session, user_id, body)
