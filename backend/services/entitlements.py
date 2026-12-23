"""Who gets the paid (Pro) features, and verifying Google Play purchases.

The server is the only authority. A client saying "I paid" is never enough:
purchases are checked with the Google Play Developer API before Pro is
granted, and billing fails closed when it isn't configured.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.orm import Session

from models.entitlement import Entitlement
from models.user import User
from utils.config import settings

logger = logging.getLogger(__name__)

_PLAY_API = "https://androidpublisher.googleapis.com/androidpublisher/v3/applications"
_PLAY_SCOPE = "https://www.googleapis.com/auth/androidpublisher"
# Subscription states that mean "has access right now" (subscriptionsv2).
_ACTIVE_STATES = {
    "SUBSCRIPTION_STATE_ACTIVE",
    "SUBSCRIPTION_STATE_IN_GRACE_PERIOD",
    "SUBSCRIPTION_STATE_CANCELED",  # cancelled but paid through expiryTime
}
# A lapsed Play subscription is re-checked with Google at most this often, so a
# renewal is picked up without the driver tapping "Restore", and an ended one
# doesn't cost a Google call on every request. Short, because Google sometimes
# processes a renewal right around the old expiry time.
RECHECK_LAPSED_AFTER = timedelta(hours=1)


class BillingNotConfigured(Exception):
    pass


class PurchaseInvalid(Exception):
    pass


def plan_for(db: Session, user: User) -> dict:
    """``{"plan": "free"|"pro", "expires_at": iso|None, "reason": str}``."""
    if settings.beta_all_pro:
        return {"plan": "pro", "expires_at": None, "reason": "beta"}
    row = db.get(Entitlement, user.id)
    if row and row.plan == "pro" and row.expires_at:
        if _aware(row.expires_at) <= _now() and row.source == "google_play":
            _recheck_lapsed(db, row)
        if _aware(row.expires_at) > _now():
            return {"plan": "pro", "expires_at": _aware(row.expires_at).isoformat(), "reason": row.source or "paid"}
    return {"plan": "free", "expires_at": None, "reason": "default"}


def _recheck_lapsed(db: Session, row: Entitlement) -> None:
    """Asks Google whether a subscription past its stored expiry has renewed.

    Play renews monthly subscriptions in the background and the app hears
    nothing about it, so without this a paying driver would drop to free when
    the first month ends. Fails closed: any error leaves the driver on free
    until the next check."""
    last_check = row.updated_at
    if last_check is not None and _now() - _aware(last_check) < RECHECK_LAPSED_AFTER:
        return
    try:
        expiry = _active_expiry(row.product_id, row.purchase_token)
    except BillingNotConfigured:
        logger.warning("Cannot re-check subscription for %s: billing is not configured", row.user_id)
        return
    except PurchaseInvalid as exc:
        logger.info("Subscription for %s has ended: %s", row.user_id, exc)
        expiry = None
    except Exception:
        logger.exception("Could not re-check subscription for %s", row.user_id)
        expiry = None
    if expiry is not None:
        row.expires_at = expiry
        logger.info("Subscription for %s renewed until %s", row.user_id, expiry.isoformat())
    row.updated_at = _now()  # stamps the check, so the next one waits
    db.commit()


def is_pro(db: Session, user: User) -> bool:
    return plan_for(db, user)["plan"] == "pro"


def verify_play_subscription(db: Session, user: User, product_id: str, purchase_token: str) -> dict:
    """Checks a subscription with Google and records the entitlement."""
    if product_id not in settings.play_product_id_list:
        raise PurchaseInvalid(f"unknown product {product_id!r}")

    existing = db.query(Entitlement).filter(Entitlement.purchase_token == purchase_token).first()
    if existing and existing.user_id != user.id:
        # One purchase, one account: stops sharing a receipt between users.
        raise PurchaseInvalid("this purchase is already linked to another account")

    expiry = _active_expiry(product_id, purchase_token)

    row = db.get(Entitlement, user.id) or Entitlement(user_id=user.id)
    row.plan = "pro"
    row.expires_at = expiry
    row.source = "google_play"
    row.product_id = product_id
    row.purchase_token = purchase_token
    row.updated_at = _now()
    db.add(row)
    db.commit()
    logger.info("Pro granted to %s until %s", user.id, expiry.isoformat())
    return plan_for(db, user)


def _active_expiry(product_id: str | None, purchase_token: str | None) -> datetime:
    """When the subscription's paid access ends, per Google. Raises
    :class:`PurchaseInvalid` when it isn't active now."""
    if not product_id or not purchase_token:
        raise PurchaseInvalid("no purchase on record")
    subscription = _fetch_subscription(purchase_token)
    state = subscription.get("subscriptionState")
    if state not in _ACTIVE_STATES:
        raise PurchaseInvalid(f"subscription is not active ({state})")
    expiry = _latest_expiry(subscription, product_id)
    if expiry is None or expiry <= _now():
        raise PurchaseInvalid("subscription has expired")
    return expiry


def _fetch_subscription(purchase_token: str) -> dict:
    """Calls purchases.subscriptionsv2.get with the service account."""
    credentials = _credentials()
    import google.auth.transport.requests

    credentials.refresh(google.auth.transport.requests.Request())
    url = f"{_PLAY_API}/{settings.play_package_name}/purchases/subscriptionsv2/tokens/{purchase_token}"
    try:
        response = httpx.get(url, headers={"Authorization": f"Bearer {credentials.token}"}, timeout=20)
    except httpx.HTTPError as exc:
        raise PurchaseInvalid(f"could not reach Google Play: {exc}") from exc
    if response.status_code in (400, 404, 410):
        raise PurchaseInvalid("Google Play does not recognise this purchase")
    response.raise_for_status()
    return response.json()


def _credentials():
    raw = settings.play_service_account_json.strip()
    if not raw or not settings.play_package_name:
        raise BillingNotConfigured("PLAY_SERVICE_ACCOUNT_JSON / PLAY_PACKAGE_NAME are not set")
    from google.oauth2 import service_account

    # Accept either the JSON itself (handy on Render) or a path to the file.
    info = json.loads(raw) if raw.startswith("{") else json.loads(open(raw, encoding="utf-8").read())
    return service_account.Credentials.from_service_account_info(info, scopes=[_PLAY_SCOPE])


def _latest_expiry(subscription: dict, product_id: str) -> datetime | None:
    expiries = []
    for item in subscription.get("lineItems") or []:
        if item.get("productId") != product_id or not item.get("expiryTime"):
            continue
        expiries.append(datetime.fromisoformat(item["expiryTime"].replace("Z", "+00:00")))
    return max(expiries) if expiries else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    # SQLite returns naive datetimes; they are stored as UTC.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
