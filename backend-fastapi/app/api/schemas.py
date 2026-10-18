from datetime import datetime
from typing import Literal

from email_validator import EmailNotValidError, validate_email
from pydantic import BaseModel, ConfigDict, Field, field_validator


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=128)
    role: Literal["admin", "user"] = "user"

    @field_validator("email")
    @classmethod
    def validate_exact_email(cls, value: str) -> str:
        """Validate syntax without normalizing the account identifier."""
        if value != value.strip():
            raise ValueError("Email must not have leading or trailing whitespace")
        try:
            validate_email(value, check_deliverability=False)
        except EmailNotValidError as exc:
            raise ValueError("Invalid email address") from exc
        return value


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    role: str
    is_active: bool
    created_at: datetime


class UserUpdate(BaseModel):
    role: Literal["admin", "user"] | None = None
    is_active: bool | None = None


class DeviceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    gateway_id: str
    name: str
    kind: str
    is_online: bool
    last_seen_at: datetime | None
    fan_state: bool | None
    light_state: bool | None


class SensorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    time: datetime
    device_id: str
    sensor_type: str
    value: float


class AlertRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    device_id: str | None
    alert_type: str
    severity: str
    message: str
    created_at: datetime
    acknowledged: bool


class ControlCommand(BaseModel):
    action: Literal["turn_on", "turn_off"]
    target: Literal["fan", "light"]
