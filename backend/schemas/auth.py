import re

from pydantic import BaseModel, Field, field_validator

from schemas.user import UserOut
from services.auth_service import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH

# Deliberately loose (real validation is "can the user receive mail"), but
# enough to reject obvious garbage and whitespace.
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(value: str) -> str:
    return (value or "").strip().lower()


def _check_email(value: str) -> str:
    email = normalize_email(value)
    if len(email) > 254 or not _EMAIL.match(email):
        raise ValueError("Enter a valid email address")
    return email


def _check_new_password(value: str) -> str:
    if len(value) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"Password must be at least {PASSWORD_MIN_LENGTH} characters")
    if len(value) > PASSWORD_MAX_LENGTH:
        raise ValueError(f"Password must be at most {PASSWORD_MAX_LENGTH} characters")
    if not value.strip():
        raise ValueError("Password cannot be only spaces")
    return value


class RegisterRequest(BaseModel):
    email: str
    password: str
    display_name: str | None = Field(default=None, max_length=80)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return _check_email(v)

    @field_validator("password")
    @classmethod
    def _password(cls, v: str) -> str:
        return _check_new_password(v)

    @field_validator("display_name")
    @classmethod
    def _display_name(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None


class LoginRequest(BaseModel):
    # No format rules beyond bounds: a login must not reveal which rule an
    # existing account would fail. Over-long input is simply a wrong password.
    email: str = Field(max_length=320)
    password: str = Field(max_length=1024)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return normalize_email(v)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(max_length=1024)
    new_password: str

    @field_validator("new_password")
    @classmethod
    def _new_password(cls, v: str) -> str:
        return _check_new_password(v)


class DeleteAccountRequest(BaseModel):
    password: str = Field(max_length=1024)


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
