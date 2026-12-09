from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class FuelLogCreate(BaseModel):
    vehicle_id: UUID
    liters_or_gallons: float = Field(gt=0, le=1000)
    cost: float | None = Field(default=None, ge=0, le=10_000_000)
    odometer: int | None = Field(default=None, ge=0, le=5_000_000)
    recorded_at: date


class FuelLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    vehicle_id: UUID
    liters_or_gallons: float
    cost: float | None = None
    odometer: int | None = None
    recorded_at: date
