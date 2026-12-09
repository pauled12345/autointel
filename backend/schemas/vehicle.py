import re
from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

# 17 characters, no I, O or Q (ISO 3779).
_VIN = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")


class VehicleBase(BaseModel):
    make: str = Field(min_length=1, max_length=60)
    model: str = Field(min_length=1, max_length=60)
    year: int
    vin: str | None = None
    nickname: str | None = Field(default=None, max_length=60)

    @field_validator("make", "model")
    @classmethod
    def _trim(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("year")
    @classmethod
    def _year(cls, value: int) -> int:
        # OBD-II arrived in 1996; allow older for completeness, but not absurd.
        latest = datetime.now(timezone.utc).year + 1
        if not 1950 <= value <= latest:
            raise ValueError(f"year must be between 1950 and {latest}")
        return value

    @field_validator("vin")
    @classmethod
    def _vin(cls, value: str | None) -> str | None:
        value = (value or "").strip().upper().replace(" ", "")
        if not value:
            return None
        if not _VIN.match(value):
            raise ValueError("VIN must be 17 characters (letters except I, O, Q, and digits)")
        return value


class VehicleCreate(VehicleBase):
    pass


class VehicleOut(VehicleBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    created_at: datetime

    # Stored rows predate validation; never fail to *read* a vehicle.
    @field_validator("vin", "year", "make", "model", mode="wrap")
    @classmethod
    def _lenient(cls, value, handler):
        try:
            return handler(value)
        except ValueError:
            return value
