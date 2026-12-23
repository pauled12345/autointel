from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class VehicleBase(BaseModel):
    make: str
    model: str
    year: int
    vin: str | None = None
    nickname: str | None = None


class VehicleCreate(VehicleBase):
    # Limits apply to new input only, so rows saved before them still load.
    make: str = Field(min_length=1, max_length=60)
    model: str = Field(min_length=1, max_length=60)
    year: int = Field(ge=1900, le=2100)
    vin: str | None = Field(default=None, max_length=32)
    nickname: str | None = Field(default=None, max_length=60)


class VehicleOut(VehicleBase):
    id: UUID
    user_id: UUID
    created_at: datetime

    class Config:
        from_attributes = True
