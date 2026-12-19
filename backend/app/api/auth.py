from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.runner import get_embedder, get_llm, is_mock_mode
from app.config import get_settings
from app.db import get_db
from app.deps import current_user
from app.errors import AppError
from app.models import User
from app.security import (
    check_rate_limit,
    create_reset_token,
    create_session_token,
    decode_reset_token,
    hash_password,
    validate_oidc_id_token,
    verify_password,
)
from app.services.audit import audit

router = APIRouter(prefix="/api", tags=["auth"])


class DevLogin(BaseModel):
    email: EmailStr
    name: str = ""


class RegisterIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=200)


class PasswordLoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class ResetRequestIn(BaseModel):
    email: EmailStr


class ResetConfirmIn(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=200)


class ProfilePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    current_password: str | None = None
    new_password: str | None = Field(default=None, min_length=8, max_length=200)


def _upsert_user(db: Session, email: str, name: str, subject: str | None = None) -> User:
    u = db.scalar(select(User).where(User.email == email.lower()))
    if not u:
        u = User(email=email.lower(), name=name or email.split("@")[0], subject=subject)
        db.add(u)
        db.flush()
    return u


@router.get("/config")
def public_config() -> dict:
    s = get_settings()
    return {"auth_mode": s.auth_mode, "ai_mode": "mock" if is_mock_mode() else "live", "llm_model": get_llm().model,
            "embedding_model": get_embedder().model, "github_mode": s.github_mode, "env": s.app_env,
            "max_upload_bytes": s.max_upload_bytes}


@router.post("/auth/register", status_code=201)
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)) -> dict:
    ip = request.client.host if request.client else "unknown"
    check_rate_limit(f"register:{ip}", max_calls=20, window_seconds=60)
    existing = db.scalar(select(User).where(User.email == body.email.lower()))
    if existing and existing.password_hash:
        raise AppError(409, "email_exists", "An account with this email already exists")
    u = existing or User(email=body.email.lower(), name=body.name.strip())
    u.name = body.name.strip()
    u.password_hash = hash_password(body.password)
    if not existing:
        db.add(u)
    db.flush()
    audit(db, "auth.register", None, u.id)
    db.commit()
    return {"token": create_session_token(u.id), "user": {"id": str(u.id), "email": u.email, "name": u.name}}


@router.post("/auth/login")
def password_login(body: PasswordLoginIn, request: Request, db: Session = Depends(get_db)) -> dict:
    ip = request.client.host if request.client else "unknown"
    check_rate_limit(f"login:{ip}", max_calls=30, window_seconds=60)
    u = db.scalar(select(User).where(User.email == body.email.lower()))
    if not u or not verify_password(body.password, u.password_hash):
        raise AppError(401, "invalid_credentials", "Invalid email or password")
    audit(db, "auth.login", None, u.id)
    db.commit()
    return {"token": create_session_token(u.id), "user": {"id": str(u.id), "email": u.email, "name": u.name}}


@router.post("/auth/password-reset/request")
def request_password_reset(body: ResetRequestIn, request: Request, db: Session = Depends(get_db)) -> dict:
    ip = request.client.host if request.client else "unknown"
    check_rate_limit(f"reset:{ip}", max_calls=10, window_seconds=60)
    u = db.scalar(select(User).where(User.email == body.email.lower()))
    out: dict = {"ok": True, "message": "If an account exists for that email, a reset link/token has been issued."}
    if u and not get_settings().is_production:
        out["reset_token"] = create_reset_token(u.id)
    return out


@router.post("/auth/password-reset/confirm")
def confirm_password_reset(body: ResetConfirmIn, db: Session = Depends(get_db)) -> dict:
    try:
        uid = decode_reset_token(body.token)
    except jwt.PyJWTError as e:
        raise AppError(401, "invalid_token", "Reset token is invalid or expired") from e
    u = db.get(User, uid)
    if not u:
        raise AppError(404, "not_found", "User not found")
    u.password_hash = hash_password(body.new_password)
    audit(db, "auth.password_reset", None, u.id)
    db.commit()
    return {"ok": True}


@router.post("/auth/dev-login")
def dev_login(body: DevLogin, db: Session = Depends(get_db)) -> dict:
    """Local development sign-in (no password, no external account). Rejected unless AUTH_MODE=local;
    config validation refuses AUTH_MODE=local when APP_ENV=production."""
    s = get_settings()
    if s.auth_mode != "local" or s.is_production:
        raise AppError(403, "forbidden", "Local sign-in is disabled")
    u = _upsert_user(db, body.email, body.name)
    audit(db, "auth.dev_login", None, u.id)
    db.commit()
    return {"token": create_session_token(u.id), "user": {"id": str(u.id), "email": u.email, "name": u.name}}


@router.get("/auth/oidc/login")
def oidc_login() -> RedirectResponse:
    s = get_settings()
    if s.auth_mode != "oidc":
        raise AppError(404, "not_found", "OIDC is not enabled")
    q = urlencode({"client_id": s.oidc_client_id, "response_type": "code", "scope": "openid email profile",
                   "redirect_uri": s.oidc_redirect_uri})
    return RedirectResponse(f"{s.oidc_issuer.rstrip('/')}/authorize?{q}")


@router.get("/auth/oidc/callback")
def oidc_callback(code: str, db: Session = Depends(get_db)) -> RedirectResponse:
    """Authorization-code exchange happens server side; the id_token is validated (JWKS signature,
    issuer, audience, expiry) before an application session is issued."""
    s = get_settings()
    if s.auth_mode != "oidc":
        raise AppError(404, "not_found", "OIDC is not enabled")
    try:
        r = httpx.post(f"{s.oidc_issuer.rstrip('/')}/token", data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": s.oidc_redirect_uri,
            "client_id": s.oidc_client_id, "client_secret": s.oidc_client_secret}, timeout=15)
        r.raise_for_status()
        claims = validate_oidc_id_token(r.json()["id_token"])
    except (httpx.HTTPError, jwt.PyJWTError, KeyError) as e:
        raise AppError(401, "unauthorized", "Sign-in could not be completed") from e
    if not claims.get("email"):
        raise AppError(401, "unauthorized", "The identity provider did not return an email address")
    u = _upsert_user(db, claims["email"], claims.get("name", ""), claims.get("sub"))
    audit(db, "auth.oidc_login", None, u.id)
    db.commit()
    return RedirectResponse(f"{s.frontend_url}/auth/callback#token={create_session_token(u.id)}")


@router.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    return {"id": str(user.id), "email": user.email, "name": user.name, "has_password": bool(user.password_hash)}


@router.patch("/me")
def update_me(body: ProfilePatch, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if body.name is not None:
        user.name = body.name.strip()
    if body.new_password is not None:
        if user.password_hash and not verify_password(body.current_password or "", user.password_hash):
            raise AppError(401, "invalid_credentials", "Current password is incorrect")
        user.password_hash = hash_password(body.new_password)
    audit(db, "auth.profile_updated", None, user.id)
    db.commit()
    return {"id": str(user.id), "email": user.email, "name": user.name, "has_password": bool(user.password_hash)}


@router.post("/auth/logout")
def logout(user: User = Depends(current_user)) -> dict:
    """Sessions are stateless tokens; the client discards the token. Kept for audit symmetry."""
    return {"ok": True}
