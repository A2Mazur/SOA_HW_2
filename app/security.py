from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Header
from passlib.context import CryptContext

from app.exceptions import ApiError

JWT_SECRET = os.getenv("JWT_SECRET", "change-me-very-secret-key")
ACCESS_TTL_MINUTES = int(os.getenv("ACCESS_TOKEN_TTL_MINUTES", "20"))
REFRESH_TTL_DAYS = int(os.getenv("REFRESH_TOKEN_TTL_DAYS", "14"))

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


@dataclass
class AuthUser:
    id: int
    role: str
    email: Optional[str] = None


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return pwd_context.verify(password, password_hash)


def _encode_token(user: AuthUser, token_type: str, expires_delta: timedelta) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "role": user.role,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def create_access_token(user: AuthUser) -> tuple[str, int]:
    expires = timedelta(minutes=ACCESS_TTL_MINUTES)
    token = _encode_token(user, "access", expires)
    return token, int(expires.total_seconds())


def create_refresh_token(user: AuthUser) -> str:
    expires = timedelta(days=REFRESH_TTL_DAYS)
    return _encode_token(user, "refresh", expires)


def decode_token(token: str, verify_exp: bool = True) -> dict:
    options = {"verify_exp": verify_exp}
    return jwt.decode(token, JWT_SECRET, algorithms=["HS256"], options=options)


def get_current_user(authorization: Optional[str] = Header(None)) -> AuthUser:
    if not authorization or not authorization.startswith("Bearer "):
        raise ApiError("TOKEN_INVALID", "Missing or invalid token", status_code=401)
    token = authorization.split(" ", 1)[1]
    try:
        payload = decode_token(token, verify_exp=True)
    except jwt.ExpiredSignatureError as exc:
        raise ApiError("TOKEN_EXPIRED", "Token expired", status_code=401) from exc
    except jwt.PyJWTError as exc:
        raise ApiError("TOKEN_INVALID", "Token invalid", status_code=401) from exc

    if payload.get("type") != "access":
        raise ApiError("TOKEN_INVALID", "Token invalid", status_code=401)

    return AuthUser(id=int(payload.get("sub")), role=payload.get("role"))


def parse_user_from_header(authorization: Optional[str]) -> Optional[AuthUser]:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization.split(" ", 1)[1]
    try:
        payload = decode_token(token, verify_exp=False)
    except jwt.PyJWTError:
        return None
    if payload.get("type") not in {"access", "refresh"}:
        return None
    sub = payload.get("sub")
    role = payload.get("role")
    if not sub or not role:
        return None
    return AuthUser(id=int(sub), role=role)
