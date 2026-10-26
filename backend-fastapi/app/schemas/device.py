"""
Pydantic schemas for Device.
"""

from datetime import datetime
from pydantic import BaseModel, ConfigDict


class DeviceCreate(BaseModel):
    id: str
    gateway_id: str | None = None
    name: str
    kind: str = "stm32"


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    gateway_id: str | None
    name: str
    kind: str
    is_online: bool
    last_seen_at: datetime | None
    fan_state: bool | None
    light_state: bool | None