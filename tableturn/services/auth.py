"""Authentication and user account management services (no FastAPI imports)."""

from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..errors import Conflict, Forbidden, NoSuchUser, Unauthorized
from ..models import User
from ..schemas import Role, TokenOut, UserCreateIn, UserListOut, UserOut, UserPatchIn
from ..security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from ..settings import Settings


def _to_user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=cast(Role, user.role),
        is_active=user.is_active,
    )


def authenticate(session: Session, username: str, password: str, settings: Settings) -> TokenOut:
    clean = (username or "").strip().lower()
    user = session.scalar(select(User).where(User.username == clean))
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        raise Unauthorized("Invalid username or password")
    access = create_access_token(user.id, user.username, user.role, settings)
    refresh = create_refresh_token(user.id, user.username, user.role, settings)
    return TokenOut(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.jwt_access_ttl_minutes * 60,
        user=_to_user_out(user),
    )


def refresh_session(session: Session, refresh_token: str, settings: Settings) -> TokenOut:
    payload = decode_token(refresh_token, settings, expected_type="refresh")
    user_id = int(payload["sub"])
    user = session.get(User, user_id)
    if user is None or not user.is_active:
        raise Unauthorized("User account is inactive or missing")
    access = create_access_token(user.id, user.username, user.role, settings)
    new_refresh = create_refresh_token(user.id, user.username, user.role, settings)
    return TokenOut(
        access_token=access,
        refresh_token=new_refresh,
        expires_in=settings.jwt_access_ttl_minutes * 60,
        user=_to_user_out(user),
    )


def get_active_user_from_token(session: Session, token: str, settings: Settings) -> User:
    payload = decode_token(token, settings, expected_type="access")
    user_id = int(payload["sub"])
    user = session.get(User, user_id)
    if user is None or not user.is_active:
        raise Unauthorized("User account is inactive or missing")
    return user


def list_users(session: Session) -> UserListOut:
    rows = session.scalars(select(User).order_by(User.id.asc())).all()
    return UserListOut(users=[_to_user_out(u) for u in rows])


def create_user(session: Session, body: UserCreateIn) -> UserOut:
    username = body.username.strip().lower()
    existing = session.scalar(select(User).where(User.username == username))
    if existing is not None:
        raise Conflict(f"Username {username!r} already exists")
    user = User(
        username=username,
        display_name=body.display_name.strip(),
        role=body.role,
        password_hash=hash_password(body.password),
        is_active=True,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return _to_user_out(user)


def update_user(session: Session, user_id: int, body: UserPatchIn) -> UserOut:
    user = session.get(User, user_id)
    if user is None:
        raise NoSuchUser(f"There is no user #{user_id}")
    if body.display_name is not None:
        user.display_name = body.display_name.strip()
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.password is not None:
        user.password_hash = hash_password(body.password)
    session.commit()
    session.refresh(user)
    return _to_user_out(user)


def authorize_bearer(
    session: Session, auth_header: str | None, settings: Settings, allowed_roles: tuple[str, ...] | None = None
) -> User:
    if not auth_header or not auth_header.startswith("Bearer "):
        raise Unauthorized("Missing Bearer authentication token")
    token = auth_header[len("Bearer ") :].strip()
    if not token:
        raise Unauthorized("Missing Bearer authentication token")
    user = get_active_user_from_token(session, token, settings)
    if allowed_roles is not None and user.role not in allowed_roles:
        raise Forbidden(f"Role '{user.role}' cannot access this resource")
    return user
