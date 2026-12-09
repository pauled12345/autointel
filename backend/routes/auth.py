import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.database import get_db
from models.entitlement import Entitlement
from models.user import User
from schemas.auth import (
    AuthResponse,
    ChangePasswordRequest,
    DeleteAccountRequest,
    LoginRequest,
    RegisterRequest,
)
from schemas.user import UserOut
from services.auth_service import (
    burn_password_check,
    create_access_token,
    get_current_user,
    hash_password,
    revoke_tokens,
    verify_password,
)
from utils.config import settings
from utils.rate_limit import SlidingWindowLimiter, client_ip, too_many

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

_window = settings.auth_rate_window_s
login_ip_limiter = SlidingWindowLimiter(limit=settings.login_attempts_per_ip, window_s=_window)
# Counts failed attempts against one account, from any address.
login_email_limiter = SlidingWindowLimiter(limit=settings.login_attempts_per_email, window_s=_window)
register_ip_limiter = SlidingWindowLimiter(limit=settings.register_attempts_per_ip, window_s=_window)
# Password re-checks by an already-authenticated caller (delete, change).
password_check_limiter = SlidingWindowLimiter(limit=settings.login_attempts_per_email, window_s=_window)

_EMAIL_TAKEN = "An account with this email already exists"
_BAD_LOGIN = "Invalid email or password"


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    wait = register_ip_limiter.check_and_hit(client_ip(request))
    if wait is not None:
        raise too_many(wait)

    if db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_EMAIL_TAKEN)

    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        # Two registrations for the same address raced; the unique index won.
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_EMAIL_TAKEN)
    db.refresh(user)
    return AuthResponse(access_token=create_access_token(user), user=user)


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    wait = login_ip_limiter.check_and_hit(client_ip(request))
    if wait is None:
        wait = login_email_limiter.retry_after(payload.email)
    if wait is not None:
        raise too_many(wait)

    user = db.query(User).filter(User.email == payload.email).first()
    if user is None:
        burn_password_check(payload.password)
    if user is None or not verify_password(payload.password, user.password_hash):
        login_email_limiter.hit(payload.email)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_BAD_LOGIN)

    login_email_limiter.reset(payload.email)
    return AuthResponse(access_token=create_access_token(user), user=user)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Signs out everywhere: every token issued to this account stops working."""
    revoke_tokens(db, user)
    db.commit()


def _require_password(user: User, password: str) -> None:
    key = str(user.id)
    wait = password_check_limiter.retry_after(key)
    if wait is not None:
        raise too_many(wait)
    if not verify_password(password, user.password_hash):
        password_check_limiter.hit(key)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Password is incorrect")
    password_check_limiter.reset(key)


@router.post("/change-password", response_model=AuthResponse)
def change_password(
    payload: ChangePasswordRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Sets a new password and signs out every other session; the response
    carries a fresh token for this device."""
    _require_password(user, payload.current_password)
    user.password_hash = hash_password(payload.new_password)
    revoke_tokens(db, user)
    db.commit()
    db.refresh(user)
    return AuthResponse(access_token=create_access_token(user), user=user)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    payload: DeleteAccountRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Permanently deletes the account and everything linked to it (vehicles,
    sessions, fault codes, readings, logs, entitlement). Google Play requires
    in-app account deletion. The password is re-checked so a leaked token
    alone can't wipe an account. Tokens stop working because the user row is
    gone (get_current_user rejects an unknown subject)."""
    _require_password(user, payload.password)
    entitlement = db.get(Entitlement, user.id)
    if entitlement:
        db.delete(entitlement)
    db.delete(user)  # ORM cascades: vehicles -> sessions -> codes/readings, logs
    db.commit()
    logger.info("account deleted", extra={"user_ref": str(user.id)})
