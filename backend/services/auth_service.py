"""Email/password accounts with stateless JWT access tokens.

Revocation: every token carries the user's ``token_version`` (claim ``ver``).
Logging out, changing the password, or deleting the account bumps or removes
it, so every token issued before that stops working on its next request.
"""

import base64
import hashlib
import hmac
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from database.database import get_db
from models.user import User
from utils.config import settings

logger = logging.getLogger(__name__)

bearer_scheme = HTTPBearer(auto_error=False)

_ITERATIONS = 200_000
_ALGORITHM = "HS256"

PASSWORD_MIN_LENGTH = 8
# PBKDF2 cost grows with input length, and nobody types a 1 KB password, so
# an upper bound stops a cheap CPU-exhaustion request.
PASSWORD_MAX_LENGTH = 128

# Compared against when the email is unknown, so a login for a missing account
# costs the same time as one with a wrong password (no user enumeration by timing).
_DUMMY_HASH = None


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        _ITERATIONS,
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode(),
    )


def verify_password(password: str, stored: str | None) -> bool:
    if not password or len(password) > PASSWORD_MAX_LENGTH:
        return False
    try:
        _algo, iterations, salt_b64, digest_b64 = (stored or "").split("$")
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(iterations))
        return hmac.compare_digest(digest, expected)
    except Exception:
        return False


def burn_password_check(password: str) -> None:
    """Spends the same work as a real check, for unknown accounts."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(uuid.uuid4().hex)
    verify_password(password or "x", _DUMMY_HASH)


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "ver": int(user.token_version or 0),
        "iss": settings.jwt_issuer,
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=_ALGORITHM)


def _unauthorized(detail: str = "Invalid token") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def decode_token(token: str) -> dict:
    """Validates signature, algorithm, issuer and the required claims.

    Every failure becomes a 401 with a generic message: the reason a token was
    rejected is useful to an attacker and useless to a legitimate client."""
    try:
        return jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[_ALGORITHM],
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "iss"]},
        )
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Token expired")
    except jwt.PyJWTError:
        raise _unauthorized()


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise _unauthorized("Not authenticated")
    payload = decode_token(credentials.credentials)

    try:
        user_id = uuid.UUID(str(payload.get("sub")))
    except (TypeError, ValueError):
        raise _unauthorized()

    user = db.get(User, user_id)
    if user is None:
        # Deleted account: its tokens die with it.
        raise _unauthorized()
    if payload.get("ver", 0) != (user.token_version or 0):
        raise _unauthorized("Session has ended. Please sign in again.")
    return user


def revoke_tokens(db: Session, user: User) -> None:
    """Invalidates every token issued to ``user`` so far."""
    user.token_version = (user.token_version or 0) + 1
    db.add(user)
