"""Who is calling: turns a Firebase ID token into a local ``User``.

Every protected route depends on :func:`get_current_user`. The first time a
Firebase account calls the API, a local ``users`` row is created for it (or,
for drivers from the old email/password login, their existing row is linked
by verified email so they keep their cars and history).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.database import get_db
from models.auth_identity import AuthIdentity
from models.user import User
from services import firebase_service
from services.firebase_service import EMAIL_NOT_VERIFIED, REAUTH_REQUIRED, FirebaseIdentity
from utils.config import settings

bearer_scheme = HTTPBearer(auto_error=False)

_DEV_IDENTITY = FirebaseIdentity(
    uid="dev-user",
    email="dev@autointel.local",
    email_verified=True,
    name="Dev Driver",
    sign_in_provider="password",
    auth_time=None,
)


@dataclass
class AuthContext:
    user: User
    identity: FirebaseIdentity


def _token(credentials: HTTPAuthorizationCredentials | None) -> str:
    if credentials is None or not credentials.credentials:
        raise firebase_service.unauthorized("Not signed in.")
    return credentials.credentials


def _require_verified(identity: FirebaseIdentity) -> None:
    if not settings.firebase_require_verified_email or identity.email_verified:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Please verify your email address. Check your inbox for the link.",
        headers={"X-Auth-Error": EMAIL_NOT_VERIFIED},
    )


def _find_or_create_user(db: Session, identity: FirebaseIdentity) -> User:
    link = db.get(AuthIdentity, identity.uid)
    if link is not None:
        user = link.user
        if identity.name and not user.display_name:
            user.display_name = identity.name[:120]
            db.commit()
        return user

    if not identity.email:
        # Phone-only or anonymous Firebase accounts: the app doesn't offer them.
        raise firebase_service.unauthorized("This sign-in method isn't supported. Use email or Google.")

    # Link a pre-Firebase account only when Firebase has proven the person owns
    # the address; otherwise anyone could register the email in Firebase and
    # take over the old account.
    user = db.query(User).filter(User.email == identity.email).first()
    if user is not None and not identity.email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email address to reach your existing account.",
            headers={"X-Auth-Error": EMAIL_NOT_VERIFIED},
        )
    if user is None:
        user = User(email=identity.email, display_name=identity.name[:120] if identity.name else None)
        db.add(user)
        db.flush()

    db.add(AuthIdentity(firebase_uid=identity.uid, user_id=user.id, provider=identity.sign_in_provider))
    try:
        db.commit()
    except IntegrityError:
        # Two first requests raced; the other one created the user and link.
        db.rollback()
        link = db.get(AuthIdentity, identity.uid)
        if link is None:
            raise
        return link.user
    db.refresh(user)
    return user


def _resolve(db: Session, token: str | None, *, check_revoked: bool = False) -> AuthContext:
    if settings.auth_disabled:
        identity = _DEV_IDENTITY
    else:
        identity = firebase_service.verify_token(token or "", check_revoked=check_revoked)
        _require_verified(identity)
    return AuthContext(user=_find_or_create_user(db, identity), identity=identity)


def get_auth_context(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> AuthContext:
    token = None if settings.auth_disabled else _token(credentials)
    return _resolve(db, token)


def get_current_user(context: AuthContext = Depends(get_auth_context)) -> User:
    return context.user


def get_recent_auth_context(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> AuthContext:
    """For destructive actions: the token must not be revoked and the driver
    must have actually signed in (password or Google) in the last few minutes,
    so a stolen or long-lived session alone can't delete an account."""
    if settings.auth_disabled:
        return _resolve(db, None)
    context = _resolve(db, _token(credentials), check_revoked=True)
    auth_time = context.identity.auth_time
    if auth_time is None or time.time() - auth_time > settings.reauth_max_age_s:
        raise firebase_service.unauthorized(
            "For your security, please sign in again to continue.", code=REAUTH_REQUIRED
        )
    return context
