"""Account endpoints. Sign-up, sign-in, password reset and email verification
all happen in the app with Firebase; the API only needs to know who is calling.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database.database import get_db
from models.ai_usage import AiUsage
from models.entitlement import Entitlement
from models.chat import ChatConversation
from models.notification import DeviceToken, Notification, NotificationSettings
from models.user import User
from routes.chat import delete_conversations
from schemas.auth import ProfileUpdate
from schemas.user import UserOut
from services import firebase_service
from services.auth_service import AuthContext, get_auth_context, get_current_user, get_recent_auth_context

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    """The signed-in driver's profile. The first call after sign-up creates it."""
    return user


@router.patch("/me", response_model=UserOut)
def update_me(payload: ProfileUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    user.display_name = payload.display_name
    db.commit()
    db.refresh(user)
    return user


@router.post("/sign-out-everywhere", status_code=status.HTTP_204_NO_CONTENT)
def sign_out_everywhere(db: Session = Depends(get_db), context: AuthContext = Depends(get_auth_context)):
    """Ends every session on every device (e.g. after losing a phone). Tokens
    already issued stop working within the hour; sensitive actions check
    revocation immediately. Push alerts stop at once: every phone's
    notification token is removed."""
    try:
        firebase_service.revoke_sessions(context.identity.uid)
    except Exception:
        logger.exception("Could not revoke Firebase sessions")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Could not sign out other devices. Please try again.")
    db.query(DeviceToken).filter(DeviceToken.user_id == context.user.id).delete(synchronize_session=False)
    db.commit()


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(db: Session = Depends(get_db), context: AuthContext = Depends(get_recent_auth_context)):
    """Permanently deletes the account and everything linked to it (vehicles,
    sessions, fault codes, readings, logs) and the Firebase sign-in itself.
    Google Play requires in-app account deletion. The driver must have signed
    in within the last few minutes, so a leaked token alone can't wipe it."""
    user = context.user
    entitlement = db.get(Entitlement, user.id)
    if entitlement:
        db.delete(entitlement)
    # Tables without an ORM relationship to User; deleted explicitly so it
    # works even where the database doesn't enforce ON DELETE CASCADE.
    for model in (AiUsage, DeviceToken, Notification, NotificationSettings):
        db.query(model).filter(model.user_id == user.id).delete(synchronize_session=False)
    conversation_ids = [
        row.id for row in db.query(ChatConversation.id).filter(ChatConversation.user_id == user.id)
    ]
    delete_conversations(db, conversation_ids)
    db.delete(user)  # ORM cascades: identities, vehicles -> sessions -> codes/readings, logs
    db.commit()
    try:
        firebase_service.delete_firebase_user(context.identity.uid)
    except Exception:
        # The data is gone; only the sign-in remains. Signing in again would
        # create a fresh empty account, and deleting again removes the login.
        logger.exception("Deleted AutoIntel data but not the Firebase account")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Your data was deleted, but your sign-in could not be removed. Please try again.",
        )
