from datetime import date
from uuid import UUID

from pydantic import BaseModel, Field


class FuelLogBase(BaseModel):
    vehicle_id: UUID
    liters_or_gallons: float
    cost: float | None = None
    odometer: int | None = None
    recorded_at: date


class FuelLogCreate(FuelLogBase):
    # Limits apply to new input only, so rows saved before them still load.
    liters_or_gallons: float = Field(gt=0, le=2000)
    cost: float | None = Field(default=None, ge=0, le=100_000_000)
    odometer: int | None = Field(default=None, ge=0, le=10_000_000)


class FuelLogOut(FuelLogBase):
    id: UUID

    class Config:
        from_attributes = True
