"""Session tokens and OIDC id_token validation (server side)."""
import uuid
from datetime import UTC, datetime, timedelta

import jwt

from app.config import get_settings

ALGO = "HS256"


def create_session_token(user_id: uuid.UUID) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "iat": now, "exp": now + timedelta(minutes=s.session_ttl_minutes), "iss": "srs-app"}
    return jwt.encode(payload, s.jwt_secret, algorithm=ALGO)


def decode_session_token(token: str) -> uuid.UUID:
    """Raises jwt.ExpiredSignatureError / jwt.InvalidTokenError."""
    data = jwt.decode(token, get_settings().jwt_secret, algorithms=[ALGO], issuer="srs-app")
    return uuid.UUID(data["sub"])


def validate_oidc_id_token(id_token: str) -> dict:
    """Validate signature (JWKS), issuer, audience and expiry of a provider id_token."""
    s = get_settings()
    jwks_url = s.oidc_issuer.rstrip("/") + "/.well-known/jwks.json"
    client = jwt.PyJWKClient(jwks_url)
    key = client.get_signing_key_from_jwt(id_token).key
    return jwt.decode(
        id_token,
        key,
        algorithms=["RS256", "ES256"],
        audience=s.oidc_audience or s.oidc_client_id,
        issuer=s.oidc_issuer,
    )
