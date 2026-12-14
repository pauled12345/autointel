"""A stand-in for Firebase Authentication so tests need no Firebase project.

It replaces the three SDK calls in ``services.firebase_service`` and raises
the real ``firebase_admin`` exceptions, so the error mapping is the code that
runs in production.
"""

from __future__ import annotations

import time
import uuid

from firebase_admin import auth


class FakeFirebase:
    def __init__(self):
        self._tokens: dict[str, dict] = {}
        self.deleted: list[str] = []
        self.revoked: list[str] = []
        self.disabled: set[str] = set()
        self.keys_unreachable = False
        self.delete_fails = False

    # --- issuing ---------------------------------------------------------

    def issue(
        self,
        *,
        uid: str | None = None,
        email: str | None = "",
        verified: bool = True,
        name: str | None = None,
        provider: str = "password",
        signed_in_ago: float = 0,
        expired: bool = False,
    ) -> str:
        uid = uid or f"uid-{uuid.uuid4().hex[:12]}"
        if email == "":
            email = f"{uid}@example.com"
        now = time.time()
        claims = {
            "uid": uid,
            "sub": uid,
            "email_verified": verified,
            "auth_time": int(now - signed_in_ago),
            "iat": int(now),
            "firebase": {"sign_in_provider": provider},
            "_expired": expired,
        }
        if email is not None:
            claims["email"] = email
        if name:
            claims["name"] = name
        token = f"fake-id-token.{uuid.uuid4().hex}"
        self._tokens[token] = claims
        return token

    def headers(self, **kwargs) -> dict:
        return {"Authorization": f"Bearer {self.issue(**kwargs)}"}

    # --- SDK replacements -------------------------------------------------

    def verify(self, token: str, check_revoked: bool) -> dict:
        if self.keys_unreachable:
            raise auth.CertificateFetchError("keys down", cause=None)
        claims = self._tokens.get(token)
        if claims is None:
            raise auth.InvalidIdTokenError("not a token we issued")
        if claims["_expired"]:
            raise auth.ExpiredIdTokenError("expired", cause=None)
        uid = claims["uid"]
        # Like the real SDK, a deleted or revoked user's token still passes a
        # plain signature check until it expires; only check_revoked sees it.
        if check_revoked and uid in self.deleted:
            raise auth.UserNotFoundError("gone")
        if check_revoked:
            if uid in self.disabled:
                raise auth.UserDisabledError("disabled")
            if uid in self.revoked:
                raise auth.RevokedIdTokenError("revoked")
        return {k: v for k, v in claims.items() if not k.startswith("_")}

    def delete_user(self, uid: str) -> None:
        if self.delete_fails:
            raise RuntimeError("firebase unreachable")
        self.deleted.append(uid)

    def revoke(self, uid: str) -> None:
        self.revoked.append(uid)
