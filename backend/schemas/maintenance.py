from datetime import date
from uuid import UUID

from pydantic import BaseModel, Field


class MaintenanceLogBase(BaseModel):
    vehicle_id: UUID
    type: str
    cost: float | None = None
    odometer: int | None = None
    notes: str | None = None
    performed_at: date


class MaintenanceLogCreate(MaintenanceLogBase):
    # Limits apply to new input only, so rows saved before them still load.
    type: str = Field(min_length=1, max_length=60)
    cost: float | None = Field(default=None, ge=0, le=100_000_000)
    odometer: int | None = Field(default=None, ge=0, le=10_000_000)
    notes: str | None = Field(default=None, max_length=2000)


class MaintenanceLogOut(MaintenanceLogBase):
    id: UUID

    class Config:
        from_attributes = True
