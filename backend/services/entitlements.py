"""Who gets the paid (Pro) features, and verifying Google Play purchases.

The server is the only authority. A client saying "I paid" is never enough:
purchases are checked with the Google Play Developer API before Pro is
granted, and billing fails closed when it isn't configured.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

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


class BillingNotConfigured(Exception):
    pass


class PurchaseInvalid(Exception):
    pass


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


def verify_play_subscription(db: Session, user: User, product_id: str, purchase_token: str) -> dict:
    """Checks a subscription with Google and records the entitlement."""
    if product_id not in settings.play_product_id_list:
        raise PurchaseInvalid(f"unknown product {product_id!r}")

    existing = db.query(Entitlement).filter(Entitlement.purchase_token == purchase_token).first()
    if existing and existing.user_id != user.id:
        # One purchase, one account: stops sharing a receipt between users.
        raise PurchaseInvalid("this purchase is already linked to another account")

    subscription = _fetch_subscription(purchase_token)
    state = subscription.get("subscriptionState")
    if state not in _ACTIVE_STATES:
        raise PurchaseInvalid(f"subscription is not active ({state})")
    expiry = _latest_expiry(subscription, product_id)
    if expiry is None or expiry <= _now():
        raise PurchaseInvalid("subscription has expired")

    row = db.get(Entitlement, user.id) or Entitlement(user_id=user.id)
    row.plan = "pro"
    row.expires_at = expiry
    row.source = "google_play"
    row.product_id = product_id
    row.purchase_token = purchase_token
    db.add(row)
    db.commit()
    logger.info("Pro granted to %s until %s (%s)", user.id, expiry.isoformat(), state)
    return plan_for(db, user)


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
