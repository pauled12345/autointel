"""Firebase Authentication on the server: verifies the ID tokens the app sends.

The app signs in with Firebase (email/password or Google) and sends the
Firebase ID token as ``Authorization: Bearer <token>``. This module checks the
token's signature, audience and expiry with the Firebase Admin SDK and turns
every failure into a clean HTTP error. It never stores passwords: Firebase
owns credentials, reset emails and email verification.

The SDK calls are wrapped in small ``_`` functions so tests can replace them
without a Firebase project.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass

import firebase_admin
from fastapi import HTTPException, status
from firebase_admin import auth, credentials

from utils.config import settings

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_app: firebase_admin.App | None = None

# Machine-readable error codes the app switches on (sent in the
# ``X-Auth-Error`` header). The detail text is safe to show a driver as-is.
EMAIL_NOT_VERIFIED = "email_not_verified"
REAUTH_REQUIRED = "reauth_required"


@dataclass(frozen=True)
class FirebaseIdentity:
    uid: str
    email: str | None
    email_verified: bool
    name: str | None
    sign_in_provider: str | None
    auth_time: int | None  # seconds since epoch of the last real sign-in

    @classmethod
    def from_claims(cls, claims: dict) -> "FirebaseIdentity":
        firebase = claims.get("firebase") or {}
        email = claims.get("email")
        return cls(
            uid=claims.get("uid") or claims["sub"],
            email=email.strip().lower() if isinstance(email, str) and email.strip() else None,
            email_verified=bool(claims.get("email_verified")),
            name=claims.get("name"),
            sign_in_provider=firebase.get("sign_in_provider"),
            auth_time=claims.get("auth_time"),
        )


def _credential():
    raw = settings.firebase_credentials_json.strip()
    if raw:
        # Render and similar hosts take the service-account JSON as one env var.
        return credentials.Certificate(json.loads(raw))
    return credentials.Certificate(settings.firebase_credentials_path)


def init_firebase() -> firebase_admin.App | None:
    """Initialises the Admin SDK once. Safe to call from every request."""
    global _app
    if settings.auth_disabled:
        return None
    if _app is not None:
        return _app
    with _lock:
        if _app is None:
            try:
                _app = firebase_admin.get_app()
            except ValueError:
                _app = firebase_admin.initialize_app(_credential())
    return _app


class FirebaseConfigError(RuntimeError):
    """The Admin SDK could not start (missing or bad service account)."""


def _ensure_app() -> None:
    try:
        init_firebase()
    except Exception as exc:
        raise FirebaseConfigError(str(exc)) from exc


# --- thin SDK wrappers (replaced in tests) --------------------------------


def _verify(token: str, check_revoked: bool) -> dict:
    _ensure_app()
    return auth.verify_id_token(token, check_revoked=check_revoked, clock_skew_seconds=10)


def _delete_user(uid: str) -> None:
    _ensure_app()
    auth.delete_user(uid)


def _revoke(uid: str) -> None:
    _ensure_app()
    auth.revoke_refresh_tokens(uid)


# --- public API -----------------------------------------------------------


def unauthorized(detail: str, code: str | None = None) -> HTTPException:
    headers = {"WWW-Authenticate": "Bearer"}
    if code:
        headers["X-Auth-Error"] = code
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail, headers=headers)


def _unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Sign-in is temporarily unavailable. Please try again.",
    )


def verify_token(token: str, *, check_revoked: bool = False) -> FirebaseIdentity:
    """Verifies a Firebase ID token.

    ``check_revoked`` costs one extra call to Firebase, so ordinary requests
    skip it (an ID token lives at most an hour) and sensitive ones such as
    account deletion turn it on.
    """
    if not token or len(token) > 4096:
        raise unauthorized("Invalid or expired sign-in. Please sign in again.")
    try:
        claims = _verify(token, check_revoked)
    except FirebaseConfigError:
        logger.exception("Firebase Admin SDK is not configured")
        raise _unavailable()
    except auth.ExpiredIdTokenError:
        raise unauthorized("Your sign-in has expired. Please sign in again.")
    except auth.RevokedIdTokenError:
        raise unauthorized("You were signed out. Please sign in again.")
    except auth.UserNotFoundError:
        raise unauthorized("This account no longer exists. Please sign up again.")
    except auth.UserDisabledError:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account has been disabled.")
    except auth.CertificateFetchError:
        # Google's signing keys were unreachable: our problem, not the user's.
        logger.warning("Firebase public keys unavailable")
        raise _unavailable()
    except (ValueError, auth.InvalidIdTokenError):
        raise unauthorized("Invalid or expired sign-in. Please sign in again.")
    except HTTPException:
        raise
    except Exception:  # SDK misconfiguration, e.g. missing service account
        logger.exception("Firebase token verification failed unexpectedly")
        raise _unavailable()
    return FirebaseIdentity.from_claims(claims)


def delete_firebase_user(uid: str) -> None:
    try:
        _delete_user(uid)
    except auth.UserNotFoundError:
        pass  # already gone: the goal is met


def revoke_sessions(uid: str) -> None:
    _revoke(uid)
