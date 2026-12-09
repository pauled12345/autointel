import math
import re
from datetime import datetime, timedelta, timezone
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from schemas import pids

# SAE J2012 shape: system letter + 4 hex digits (P0171, U0100, B1A2F).
_DTC = re.compile(r"^[PCBU][0-9A-F]{4}$")
# Idempotency keys from the app: a UUID or similar opaque token.
_CLIENT_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

# Readings stamped further in the future than this are clock errors or forgeries.
_MAX_CLOCK_SKEW = timedelta(minutes=10)
_EARLIEST = datetime(2000, 1, 1, tzinfo=timezone.utc)
MAX_BATCH_READINGS = 500


def _check_client_id(value: str | None) -> str | None:
    if value is None:
        return None
    if not _CLIENT_ID.match(value):
        raise ValueError("client_id must be 8-64 letters, digits, '-' or '_'")
    return value


class DiagnosticSessionCreate(BaseModel):
    vehicle_id: UUID
    # Retrying a start with the same client_id returns the same session.
    client_id: str | None = None

    @field_validator("client_id")
    @classmethod
    def _client(cls, value: str | None) -> str | None:
        return _check_client_id(value)


class DiagnosticSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    vehicle_id: UUID
    client_id: str | None = None
    started_at: datetime
    ended_at: datetime | None = None


def normalise_code(value: str) -> str:
    """Uppercase, and reject anything that is not a DTC: the code is sent to
    the LLM, so free text here would be a prompt-injection channel."""
    code = (value or "").strip().upper()
    if not _DTC.match(code):
        raise ValueError("code must look like P0171, C0035, B1000 or U0100")
    return code


class FaultCodeCreate(BaseModel):
    session_id: UUID
    code: str
    # Goes into the LLM prompt, so it is bounded like any user text.
    raw_description: str | None = Field(default=None, max_length=300)

    @field_validator("code")
    @classmethod
    def _normalise_code(cls, value: str) -> str:
        return normalise_code(value)


class FaultCodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    session_id: UUID
    code: str
    raw_description: str | None = None
    ai_explanation: str | None = None
    severity: str | None = None
    status: str


class SensorReadingIn(BaseModel):
    client_id: str | None = None
    pid: str = Field(max_length=40)
    value: float
    unit: str | None = Field(default=None, max_length=16)
    recorded_at: datetime

    @field_validator("client_id")
    @classmethod
    def _client(cls, value: str | None) -> str | None:
        return _check_client_id(value)

    @field_validator("recorded_at")
    @classmethod
    def _recorded_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)  # the app sends UTC
        if value < _EARLIEST or value > datetime.now(timezone.utc) + _MAX_CLOCK_SKEW:
            raise ValueError("recorded_at is outside the plausible range")
        return value

    @model_validator(mode="after")
    def _check_pid(self):
        rule = pids.resolve(self.pid)
        if rule is None:
            raise ValueError(f"unknown pid {self.pid!r}; accepted: {', '.join(pids.accepted_names())}")
        if not math.isfinite(self.value):
            raise ValueError("value must be a finite number")
        if not rule.minimum <= self.value <= rule.maximum:
            raise ValueError(f"{rule.key} must be between {rule.minimum} and {rule.maximum}")
        if self.unit is not None and self.unit.strip() and self.unit.strip() not in rule.units:
            raise ValueError(f"{rule.key} is measured in {rule.units[0]}")
        self.pid = rule.key
        self.unit = rule.units[0]
        return self


class SensorReadingCreate(SensorReadingIn):
    session_id: UUID


class SensorReadingBatch(BaseModel):
    session_id: UUID
    readings: list[SensorReadingIn] = Field(min_length=1, max_length=MAX_BATCH_READINGS)
