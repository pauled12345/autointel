from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class MaintenanceLogCreate(BaseModel):
    vehicle_id: UUID
    type: str = Field(min_length=1, max_length=60)
    cost: float | None = Field(default=None, ge=0, le=10_000_000)
    odometer: int | None = Field(default=None, ge=0, le=5_000_000)
    notes: str | None = Field(default=None, max_length=2000)
    performed_at: date


class MaintenanceLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    vehicle_id: UUID
    type: str
    cost: float | None = None
    odometer: int | None = None
    notes: str | None = None
    performed_at: date
