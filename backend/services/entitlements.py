"""Who gets the paid (Pro) features, and the Google Play subscription lifecycle.

The server is the only authority. A client saying "I paid" is never enough:
every state change is read from the Google Play Developer API
(purchases.subscriptionsv2.get), including the ones a Real-time Developer
Notification announces. A notification's own content is never trusted.

Lifecycle:
    verify (app, after purchase/restore) -> Pro until Google's expiryTime
    RTDN (renewed, recovered, cancelled, on hold, expired, revoked, ...)
        -> re-fetch from Google -> update the row
    voided purchase (refund/chargeback) -> revoke immediately
    GET /billing/plan after expiry -> re-check Google (at most hourly), so a
        renewal is picked up even if a notification was lost
    python -m services.entitlements reconcile -> re-check every subscription

Billing fails closed: unconfigured or unreachable Google never grants Pro, and
an outage never takes Pro away from a user who has it.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models.entitlement import Entitlement
from models.user import User
from utils.config import settings

logger = logging.getLogger(__name__)

_PLAY_API = "https://androidpublisher.googleapis.com/androidpublisher/v3/applications"
_PLAY_SCOPE = "https://www.googleapis.com/auth/androidpublisher"

# subscriptionsv2 states that mean "has access right now".
ACCESS_STATES = {
    "SUBSCRIPTION_STATE_ACTIVE",
    "SUBSCRIPTION_STATE_IN_GRACE_PERIOD",  # payment failing, Google is retrying
    "SUBSCRIPTION_STATE_CANCELED",  # auto-renew off, paid through expiryTime
}
# Everything else (EXPIRED, ON_HOLD, PAUSED, PENDING, PENDING_PURCHASE_CANCELED,
# UNSPECIFIED, or anything Google adds later) means no access.

# In grace period Google keeps retrying payment; access continues even if the
# expiry has passed. Grant short extensions and re-check, rather than guess
# the grace length.
_GRACE_EXTENSION = timedelta(hours=6)


class BillingNotConfigured(Exception):
    pass


class BillingUnavailable(Exception):
    """Google could not be reached or failed. Retryable; not the user's fault."""


class PurchaseInvalid(Exception):
    pass


def account_ref(user: User) -> str:
    """Opaque id the app passes to Google Play as obfuscatedAccountId at
    purchase, binding the subscription to this account. Not reversible to
    the user id or email (Google forbids personal data there)."""
    return hashlib.sha256(f"autointel-account:{user.id}".encode()).hexdigest()[:64]


# ---------------------------------------------------------------------------
# Reading the plan
# ---------------------------------------------------------------------------


def plan_for(db: Session, user: User) -> dict:
    """``{"plan": "free"|"pro", "expires_at": iso|None, "reason": str}``."""
    if settings.beta_all_pro:
        return {"plan": "pro", "expires_at": None, "reason": "beta"}
    row = db.get(Entitlement, user.id)
    if row and row.plan == "pro" and row.expires_at and _aware(row.expires_at) > _now():
        return {"plan": "pro", "expires_at": _aware(row.expires_at).isoformat(), "reason": row.source or "paid"}
    return {"plan": "free", "expires_at": None, "reason": "default"}


def is_pro(db: Session, user: User) -> bool:
    return plan_for(db, user)["plan"] == "pro"


def refresh_if_lapsed(db: Session, user: User) -> None:
    """Re-checks a lapsed subscription with Google, at most once per
    PLAY_RECHECK_INTERVAL_S. Renewals extend the expiry, so a user whose
    stored expiry passed is usually just waiting for this. Never raises."""
    if settings.beta_all_pro:
        return
    row = db.get(Entitlement, user.id)
    if not row or not row.purchase_token or row.source != "google_play":
        return
    if row.expires_at and _aware(row.expires_at) > _now():
        return
    if row.subscription_state in ("SUBSCRIPTION_STATE_EXPIRED", "VOIDED"):
        return  # terminal: only a new purchase (new token) brings Pro back
    if row.last_verified_at and _now() - _aware(row.last_verified_at) < timedelta(
        seconds=settings.play_recheck_interval_s
    ):
        return
    try:
        _refresh_row(db, row)
        db.commit()
    except (BillingNotConfigured, BillingUnavailable, PurchaseInvalid) as exc:
        db.rollback()
        logger.info("subscription re-check skipped: %s", exc)


# ---------------------------------------------------------------------------
# Verification (from the app)
# ---------------------------------------------------------------------------


def verify_play_subscription(db: Session, user: User, product_id: str, purchase_token: str) -> dict:
    """Checks a subscription with Google and records the entitlement.

    Idempotent: verifying the same token again for the same user refreshes the
    row. A token already linked to another account is refused."""
    if product_id not in settings.play_product_id_list:
        raise PurchaseInvalid("unknown product")

    _claim_check(db, user, purchase_token)
    subscription = _fetch_subscription(purchase_token)

    expected = account_ref(user)
    obfuscated = (subscription.get("externalAccountIdentifiers") or {}).get("obfuscatedExternalAccountId")
    if obfuscated and obfuscated != expected:
        raise PurchaseInvalid("this subscription belongs to a different AutoIntel account")

    state, expiry = _evaluate(subscription, product_id)
    if state not in ACCESS_STATES:
        raise PurchaseInvalid(f"subscription is not active ({state})")
    if expiry is None or (expiry <= _now() and state != "SUBSCRIPTION_STATE_IN_GRACE_PERIOD"):
        raise PurchaseInvalid("subscription has expired")

    row = db.get(Entitlement, user.id) or Entitlement(user_id=user.id)
    row.source = "google_play"
    row.product_id = product_id
    row.purchase_token = purchase_token
    _apply(row, state, expiry)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # Another account claimed the same token at the same moment.
        db.rollback()
        raise PurchaseInvalid("this purchase is already linked to another account")
    logger.info(
        "pro granted",
        extra={"user_ref": str(user.id), "state": state, "expires_at": row.expires_at.isoformat()},
    )
    return plan_for(db, user)


def _claim_check(db: Session, user: User, purchase_token: str) -> None:
    existing = db.query(Entitlement).filter(Entitlement.purchase_token == purchase_token).first()
    if existing and existing.user_id != user.id:
        # One purchase, one account: stops sharing a receipt between users.
        raise PurchaseInvalid("this purchase is already linked to another account")


# ---------------------------------------------------------------------------
# Real-time Developer Notifications (Pub/Sub push)
# ---------------------------------------------------------------------------

# subscriptionNotification.notificationType values, for logs only: whatever the
# type, the state is re-read from Google.
NOTIFICATION_TYPES = {
    1: "RECOVERED", 2: "RENEWED", 3: "CANCELED", 4: "PURCHASED", 5: "ON_HOLD",
    6: "IN_GRACE_PERIOD", 7: "RESTARTED", 8: "PRICE_CHANGE_CONFIRMED", 9: "DEFERRED",
    10: "PAUSED", 11: "PAUSE_SCHEDULE_CHANGED", 12: "REVOKED", 13: "EXPIRED",
    17: "ITEMS_CHANGED", 18: "CANCELLATION_SCHEDULED", 19: "PRICE_CHANGE_UPDATED",
    20: "PENDING_PURCHASE_CANCELED",
}


def decode_rtdn(envelope: dict) -> dict:
    """Pub/Sub push body -> the DeveloperNotification dict."""
    try:
        data = envelope["message"]["data"]
        return json.loads(base64.b64decode(data))
    except (KeyError, TypeError, ValueError, binascii.Error) as exc:
        raise PurchaseInvalid("malformed notification") from exc


def handle_rtdn(db: Session, notification: dict) -> str:
    """Applies one notification. Returns what happened (for logs and tests).

    Pub/Sub retries anything that isn't a 2xx, so this only raises for
    transient problems (BillingUnavailable) where a retry can help."""
    if notification.get("packageName") and notification["packageName"] != settings.play_package_name:
        return "ignored:other-package"
    if "testNotification" in notification:
        logger.info("play test notification received")
        return "test"

    voided = notification.get("voidedPurchaseNotification")
    if voided:
        row = _row_for_token(db, voided.get("purchaseToken"))
        if row is None:
            return "ignored:unknown-token"
        row.plan = "free"
        row.expires_at = _now()
        row.subscription_state = "VOIDED"
        row.last_verified_at = _now()
        db.commit()
        logger.info("subscription voided (refund/chargeback)", extra={"user_ref": str(row.user_id)})
        return "revoked"

    sub = notification.get("subscriptionNotification")
    if not sub:
        return "ignored:no-subscription"
    token = sub.get("purchaseToken")
    kind = NOTIFICATION_TYPES.get(sub.get("notificationType"), str(sub.get("notificationType")))

    try:
        subscription = _fetch_subscription(token)
    except PurchaseInvalid:
        # Google no longer knows the token: treat as ended.
        row = _row_for_token(db, token)
        if row is None:
            return "ignored:unknown-token"
        _apply(row, "SUBSCRIPTION_STATE_EXPIRED", None)
        db.commit()
        return "expired"

    row = _row_for_token(db, token)
    if row is None:
        # An upgrade/resubscribe issues a new token linked to the old one.
        linked = subscription.get("linkedPurchaseToken")
        row = _row_for_token(db, linked) if linked else None
        if row is None:
            # Bought but not yet verified by the app; verify will record it.
            logger.info("rtdn for unknown token", extra={"notification": kind})
            return "ignored:unknown-token"
        row.purchase_token = token

    state, expiry = _evaluate(subscription, row.product_id)
    _apply(row, state, expiry)
    db.commit()
    logger.info(
        "subscription updated",
        extra={"user_ref": str(row.user_id), "notification": kind, "state": state, "plan": row.plan},
    )
    return f"updated:{state}"


# ---------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------


def reconcile_all(db: Session) -> dict:
    """Re-reads every Google Play entitlement from Google. Run on a schedule
    (daily is plenty) as a backstop for lost notifications."""
    counts = {"checked": 0, "changed": 0, "failed": 0}
    rows = db.query(Entitlement).filter(
        Entitlement.source == "google_play", Entitlement.purchase_token.isnot(None)
    ).all()
    for row in rows:
        before = (row.plan, row.expires_at, row.subscription_state)
        try:
            _refresh_row(db, row)
            db.commit()
        except (BillingUnavailable, PurchaseInvalid) as exc:
            db.rollback()
            counts["failed"] += 1
            logger.warning("reconcile failed for one subscription: %s", exc)
            continue
        counts["checked"] += 1
        if (row.plan, row.expires_at, row.subscription_state) != before:
            counts["changed"] += 1
    return counts


def _refresh_row(db: Session, row: Entitlement) -> None:
    try:
        subscription = _fetch_subscription(row.purchase_token)
    except PurchaseInvalid:
        _apply(row, "SUBSCRIPTION_STATE_EXPIRED", None)
        return
    state, expiry = _evaluate(subscription, row.product_id)
    _apply(row, state, expiry)


# ---------------------------------------------------------------------------
# State evaluation
# ---------------------------------------------------------------------------


def _evaluate(subscription: dict, product_id: str | None) -> tuple[str, datetime | None]:
    state = subscription.get("subscriptionState") or "SUBSCRIPTION_STATE_UNSPECIFIED"
    return state, _latest_expiry(subscription, product_id)


def _apply(row: Entitlement, state: str, expiry: datetime | None) -> None:
    """Writes Google's view onto the row. Access only for access states, and
    only until Google's expiry (grace period: short rolling extensions)."""
    now = _now()
    row.subscription_state = state
    row.last_verified_at = now
    if state in ACCESS_STATES and expiry is not None and expiry > now:
        row.plan, row.expires_at = "pro", expiry
    elif state == "SUBSCRIPTION_STATE_IN_GRACE_PERIOD":
        row.plan, row.expires_at = "pro", now + _GRACE_EXTENSION
    else:
        row.plan = "free"
        row.expires_at = min(expiry, now) if expiry else now


def _latest_expiry(subscription: dict, product_id: str | None) -> datetime | None:
    expiries = []
    for item in subscription.get("lineItems") or []:
        if product_id and item.get("productId") != product_id:
            continue
        if not item.get("expiryTime"):
            continue
        try:
            expiries.append(datetime.fromisoformat(item["expiryTime"].replace("Z", "+00:00")))
        except ValueError:
            continue
    return max(expiries) if expiries else None


def _row_for_token(db: Session, token: str | None) -> Entitlement | None:
    if not token:
        return None
    return db.query(Entitlement).filter(Entitlement.purchase_token == token).first()


# ---------------------------------------------------------------------------
# Google Play Developer API
# ---------------------------------------------------------------------------


def _fetch_subscription(purchase_token: str) -> dict:
    """Calls purchases.subscriptionsv2.get with the service account.

    Raises PurchaseInvalid when Google says the token is not a purchase,
    BillingUnavailable when Google can't be reached or errors (retryable)."""
    credentials = _credentials()
    try:
        import google.auth.transport.requests

        credentials.refresh(google.auth.transport.requests.Request())
    except Exception as exc:
        logger.error("could not obtain a Play API access token: %s", type(exc).__name__)
        raise BillingUnavailable("could not authenticate with Google Play") from exc

    url = f"{_PLAY_API}/{settings.play_package_name}/purchases/subscriptionsv2/tokens/{purchase_token}"
    try:
        response = httpx.get(url, headers={"Authorization": f"Bearer {credentials.token}"}, timeout=20)
    except httpx.HTTPError as exc:
        # Never include the exception text: it contains the URL, i.e. the token.
        logger.warning("Google Play unreachable: %s", type(exc).__name__)
        raise BillingUnavailable("could not reach Google Play") from exc
    if response.status_code in (400, 404, 410):
        raise PurchaseInvalid("Google Play does not recognise this purchase")
    if response.status_code in (401, 403):
        logger.error("Play API refused the service account (HTTP %s)", response.status_code)
        raise BillingUnavailable("Google Play rejected our credentials")
    if response.status_code >= 400:
        logger.warning("Play API error HTTP %s", response.status_code)
        raise BillingUnavailable(f"Google Play error {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise BillingUnavailable("Google Play returned an unreadable response") from exc


def _credentials():
    raw = settings.play_service_account_json.strip()
    if not raw or not settings.play_package_name:
        raise BillingNotConfigured("PLAY_SERVICE_ACCOUNT_JSON / PLAY_PACKAGE_NAME are not set")
    from google.oauth2 import service_account

    try:
        # Accept either the JSON itself (handy on Render) or a path to the file.
        if raw.startswith("{"):
            info = json.loads(raw)
        else:
            with open(raw, encoding="utf-8") as handle:
                info = json.load(handle)
        return service_account.Credentials.from_service_account_info(info, scopes=[_PLAY_SCOPE])
    except (OSError, ValueError) as exc:
        logger.error("PLAY_SERVICE_ACCOUNT_JSON is unreadable: %s", type(exc).__name__)
        raise BillingNotConfigured("PLAY_SERVICE_ACCOUNT_JSON is unreadable") from exc


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    # SQLite returns naive datetimes; they are stored as UTC.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def main(argv: list[str] | None = None) -> int:
    import sys

    args = argv if argv is not None else sys.argv[1:]
    if args != ["reconcile"]:
        print("usage: python -m services.entitlements reconcile")
        return 2
    from database.database import SessionLocal

    with SessionLocal() as db:
        counts = reconcile_all(db)
    print(json.dumps(counts))
    return 0 if counts["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
