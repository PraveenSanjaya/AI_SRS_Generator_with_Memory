"""Session tokens, password hashing (scrypt), reset tokens, rate limiting, and OIDC validation."""
import hashlib
import hmac
import os
import time
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import jwt

from app.config import get_settings
from app.errors import AppError

ALGO = "HS256"
_RATE_BUCKETS: dict[str, list[float]] = defaultdict(list)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        return False
    try:
        _, salt_hex, dk_hex = stored.split("$", 2)
        dk = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(dk.hex(), dk_hex)
    except (ValueError, TypeError):
        return False


def create_session_token(user_id: uuid.UUID) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "iat": now, "exp": now + timedelta(minutes=s.session_ttl_minutes), "iss": "srs-app"}
    return jwt.encode(payload, s.jwt_secret, algorithm=ALGO)


def decode_session_token(token: str) -> uuid.UUID:
    """Raises jwt.ExpiredSignatureError / jwt.InvalidTokenError."""
    data = jwt.decode(token, get_settings().jwt_secret, algorithms=[ALGO], issuer="srs-app")
    return uuid.UUID(data["sub"])


def create_reset_token(user_id: uuid.UUID) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "purpose": "password_reset", "iat": now, "exp": now + timedelta(minutes=15), "iss": "srs-app"}
    return jwt.encode(payload, s.jwt_secret, algorithm=ALGO)


def decode_reset_token(token: str) -> uuid.UUID:
    data = jwt.decode(token, get_settings().jwt_secret, algorithms=[ALGO], issuer="srs-app")
    if data.get("purpose") != "password_reset":
        raise jwt.InvalidTokenError("Invalid reset token")
    return uuid.UUID(data["sub"])


def check_rate_limit(key: str, max_calls: int = 30, window_seconds: int = 60) -> None:
    if get_settings().app_env == "test":
        return
    now = time.monotonic()
    cutoff = now - window_seconds
    bucket = [t for t in _RATE_BUCKETS[key] if t > cutoff]
    if len(bucket) >= max_calls:
        _RATE_BUCKETS[key] = bucket
        raise AppError(429, "rate_limited", "Too many requests; please wait a moment and try again.")
    bucket.append(now)
    _RATE_BUCKETS[key] = bucket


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
