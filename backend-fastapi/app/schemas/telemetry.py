"""Schemas for persisted telemetry and alerts."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SensorReadingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    time: datetime
    device_id: str
    sensor_type: str
    value: float


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    device_id: str | None
    alert_type: str
    severity: str
    message: str
    created_at: datetime
    acknowledged: bool
