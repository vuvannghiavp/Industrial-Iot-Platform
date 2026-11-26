"""
Pydantic schemas for Device.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


DEVICE_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,99}$"


class DeviceCreate(BaseModel):
    id: str = Field(pattern=DEVICE_ID_PATTERN)
    gateway_id: str | None = Field(default=None, min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=120)
    kind: str = Field(default="stm32", min_length=1, max_length=50)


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
    gateway_id: str | None = Field(default=None, min_length=1, max_length=100)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    kind: str | None = Field(default=None, min_length=1, max_length=50)


class DeviceControlCommand(BaseModel):
    target: Literal["fan", "light"]
    action: Literal["turn_on", "turn_off"]


class DeviceControlResult(BaseModel):
    status: Literal["accepted"]
    command_id: str
    device_id: str
    target: Literal["fan", "light"]
    action: Literal["turn_on", "turn_off"]
    message: str


class DeviceLightModeCommand(BaseModel):
    mode: Literal["auto", "manual"]


class DeviceLightModeResult(BaseModel):
    status: Literal["accepted"]
    command_id: str
    device_id: str
    mode: Literal["auto", "manual"]
    message: str


class DeviceCommandOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    device_id: str
    requested_by: int | None
    target: str
    action: str
    status: Literal["accepted", "confirmed", "failed", "timed_out"]
    error: str | None
    created_at: datetime
    completed_at: datetime | None
