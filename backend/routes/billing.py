import hmac
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database.database import get_db
from models.user import User
from services.auth_service import get_current_user
from services.entitlements import (
    BillingNotConfigured,
    BillingUnavailable,
    PurchaseInvalid,
    account_ref,
    decode_rtdn,
    handle_rtdn,
    plan_for,
    refresh_if_lapsed,
    verify_play_subscription,
)
from utils.config import settings
from utils.rate_limit import SlidingWindowLimiter, too_many

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/billing", tags=["billing"])

# Each verify costs a Google API call; stop one account from hammering it.
verify_limiter = SlidingWindowLimiter(limit=20, window_s=3600)


class PlanOut(BaseModel):
    plan: str
    expires_at: str | None = None
    reason: str
    # Pass to Google Play as obfuscatedAccountId (PurchaseParam.applicationUserName)
    # so the subscription is bound to this account.
    account_ref: str | None = None


class PlayPurchase(BaseModel):
    product_id: str = Field(max_length=100)
    purchase_token: str = Field(min_length=10, max_length=4096, pattern=r"^[A-Za-z0-9._:-]+$")


@router.get("/plan", response_model=PlanOut)
def get_plan(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    refresh_if_lapsed(db, user)
    return {**plan_for(db, user), "account_ref": account_ref(user)}


@router.post("/play/verify", response_model=PlanOut)
def verify_play(payload: PlayPurchase, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    wait = verify_limiter.check_and_hit(str(user.id))
    if wait is not None:
        raise too_many(wait)
    try:
        plan = verify_play_subscription(db, user, payload.product_id, payload.purchase_token)
    except BillingNotConfigured:
        # Fail closed: never grant Pro without verifying with Google.
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Billing is not available yet.")
    except BillingUnavailable:
        # Retryable: the app keeps the purchase unacknowledged and retries.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not confirm the purchase with Google Play right now. It will retry automatically.",
            headers={"Retry-After": "60"},
        )
    except PurchaseInvalid as exc:
        raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=str(exc))
    return {**plan, "account_ref": account_ref(user)}


@router.post("/play/rtdn", status_code=status.HTTP_204_NO_CONTENT, include_in_schema=False)
async def play_rtdn(request: Request, token: str = Query(default=""), db: Session = Depends(get_db)):
    """Google Play Real-time Developer Notifications, pushed by Pub/Sub to
    /billing/play/rtdn?token=<PLAY_RTDN_TOKEN>.

    Responses: 204 handled (or deliberately ignored), 400 malformed (Pub/Sub
    stops retrying after its policy), 503 transient (Pub/Sub retries).
    """
    expected = settings.play_rtdn_token
    if not expected:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    if not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN)
    try:
        envelope = await request.json()
        notification = decode_rtdn(envelope)
        outcome = handle_rtdn(db, notification)
    except PurchaseInvalid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="malformed notification")
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="malformed notification")
    except (BillingUnavailable, BillingNotConfigured):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE)
    logger.info("rtdn handled", extra={"outcome": outcome})
