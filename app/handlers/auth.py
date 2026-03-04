from __future__ import annotations

from sqlalchemy.orm import Session
import jwt

from generated.models import AuthResponse, LoginRequest, RefreshRequest, RegisterRequest
from app.exceptions import ApiError
from app.models import Role, User
from app.security import AuthUser, create_access_token, create_refresh_token, decode_token, hash_password, verify_password


def register_user(body: RegisterRequest, db: Session) -> AuthResponse:
    existing = db.query(User).filter(User.email == body.email).first()
    if existing:
        raise ApiError(
            "VALIDATION_ERROR",
            "Email already registered",
            status_code=400,
            details={"field": "email", "message": "already exists"},
        )

    role = Role(body.role.value) if body.role else Role.USER
    user = User(email=body.email, password_hash=hash_password(body.password), role=role)
    db.add(user)
    db.commit()
    db.refresh(user)

    auth_user = AuthUser(id=user.id, role=user.role.value, email=user.email)
    access_token, expires_in = create_access_token(auth_user)
    refresh_token = create_refresh_token(auth_user)
    return AuthResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="Bearer",
        expires_in=expires_in,
    )


def login_user(body: LoginRequest, db: Session) -> AuthResponse:
    user = db.query(User).filter(User.email == body.email).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise ApiError("TOKEN_INVALID", "Invalid credentials", status_code=401)

    auth_user = AuthUser(id=user.id, role=user.role.value, email=user.email)
    access_token, expires_in = create_access_token(auth_user)
    refresh_token = create_refresh_token(auth_user)
    return AuthResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="Bearer",
        expires_in=expires_in,
    )


def refresh_token(body: RefreshRequest, db: Session) -> AuthResponse:
    try:
        payload = decode_token(body.refresh_token, verify_exp=True)
    except jwt.PyJWTError as exc:
        raise ApiError("REFRESH_TOKEN_INVALID", "Refresh token invalid", status_code=401) from exc

    if payload.get("type") != "refresh":
        raise ApiError("REFRESH_TOKEN_INVALID", "Refresh token invalid", status_code=401)

    user_id = int(payload.get("sub"))
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise ApiError("REFRESH_TOKEN_INVALID", "Refresh token invalid", status_code=401)

    auth_user = AuthUser(id=user.id, role=user.role.value, email=user.email)
    access_token, expires_in = create_access_token(auth_user)
    refresh_token = create_refresh_token(auth_user)
    return AuthResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="Bearer",
        expires_in=expires_in,
    )
