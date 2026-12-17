from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.runner import get_embedder, get_llm, is_mock_mode
from app.config import get_settings
from app.db import get_db
from app.deps import current_user
from app.errors import AppError
from app.models import User
from app.security import create_session_token, validate_oidc_id_token
from app.services.audit import audit

router = APIRouter(prefix="/api", tags=["auth"])


class DevLogin(BaseModel):
    email: EmailStr
    name: str = ""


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
    return {"id": str(user.id), "email": user.email, "name": user.name}


@router.post("/auth/logout")
def logout(user: User = Depends(current_user)) -> dict:
    """Sessions are stateless tokens; the client discards the token. Kept for audit symmetry."""
    return {"ok": True}
