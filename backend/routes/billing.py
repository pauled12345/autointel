from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database.database import get_db
from models.user import User
from services.auth_service import get_current_user
from services.entitlements import BillingNotConfigured, PurchaseInvalid, plan_for, verify_play_subscription

router = APIRouter(prefix="/billing", tags=["billing"])


class PlanOut(BaseModel):
    plan: str
    expires_at: str | None = None
    reason: str


class PlayPurchase(BaseModel):
    product_id: str = Field(max_length=100)
    purchase_token: str = Field(min_length=10, max_length=4096)


@router.get("/plan", response_model=PlanOut)
def get_plan(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return plan_for(db, user)


@router.post("/play/verify", response_model=PlanOut)
def verify_play(payload: PlayPurchase, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return verify_play_subscription(db, user, payload.product_id, payload.purchase_token)
    except BillingNotConfigured:
        # Fail closed: never grant Pro without verifying with Google.
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Billing is not available yet.")
    except PurchaseInvalid as exc:
        raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=str(exc))
