"""
Pydantic schemas for Device.
"""

from datetime import datetime
from typing import Literal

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


class DeviceUpdate(BaseModel):
    gateway_id: str | None = None
    name: str | None = None
    kind: str | None = None


class DeviceControlCommand(BaseModel):
    target: Literal["fan", "light"]
    action: Literal["turn_on", "turn_off"]


class DeviceControlResult(BaseModel):
    status: Literal["accepted"]
    device_id: str
    target: Literal["fan", "light"]
    action: Literal["turn_on", "turn_off"]
    message: str


class DeviceLightModeCommand(BaseModel):
    mode: Literal["auto", "manual"]


class DeviceLightModeResult(BaseModel):
    status: Literal["accepted"]
    device_id: str
    mode: Literal["auto", "manual"]
    message: str
