"""Password hashing (Argon2id) and JWT token creation/verification. No FastAPI imports."""

from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from .errors import Unauthorized
from .settings import Settings

_HASHER = PasswordHasher()


def hash_password(password: str) -> str:
    return _HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _HASHER.verify(password_hash, password)
    except VerifyMismatchError:
        return False


def _create_token(user_id: int, username: str, role: str, token_type: str, ttl_minutes: int, settings: Settings) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm="HS256")


def create_access_token(user_id: int, username: str, role: str, settings: Settings) -> str:
    return _create_token(user_id, username, role, "access", settings.jwt_access_ttl_minutes, settings)


def create_refresh_token(user_id: int, username: str, role: str, settings: Settings) -> str:
    return _create_token(user_id, username, role, "refresh", settings.jwt_refresh_ttl_minutes, settings)


def decode_token(token: str, settings: Settings, expected_type: str = "access") -> dict:
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise Unauthorized("Invalid or expired authentication token") from exc
    if payload.get("type") != expected_type:
        raise Unauthorized("Invalid token type")
    return payload
