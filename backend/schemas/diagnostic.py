import re

from pydantic import BaseModel, Field, field_validator
from uuid import UUID
from datetime import datetime

# SAE J2012 shape: system letter + 4 hex digits (P0171, U0100, B1A2F).
_DTC = re.compile(r"^[PCBU][0-9A-F]{4}$")

class DiagnosticSessionCreate(BaseModel):
    vehicle_id: UUID

class DiagnosticSessionOut(BaseModel):
    id: UUID
    vehicle_id: UUID
    started_at: datetime
    ended_at: datetime | None = None

    class Config:
        from_attributes = True

class FaultCodeCreate(BaseModel):
    session_id: UUID
    code: str
    # Goes into the LLM prompt, so it is bounded like any user text.
    raw_description: str | None = Field(default=None, max_length=300)

    @field_validator("code")
    @classmethod
    def _normalise_code(cls, value: str) -> str:
        """Uppercase, and reject anything that is not a DTC: the code is sent to
        the LLM, so free text here would be a prompt-injection channel."""
        code = (value or "").strip().upper()
        if not _DTC.match(code):
            raise ValueError("code must look like P0171, C0035, B1000 or U0100")
        return code

class FaultCodeOut(BaseModel):
    id: UUID
    session_id: UUID
    code: str
    raw_description: str | None = None
    ai_explanation: str | None = None
    severity: str | None = None
    status: str

    class Config:
        from_attributes = True

class SensorReadingCreate(BaseModel):
    session_id: UUID
    pid: str
    value: float
    unit: str | None = None
    recorded_at: datetime
