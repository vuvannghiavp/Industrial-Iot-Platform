"""Schemas for persisted telemetry and alerts."""

from datetime import UTC, datetime, timedelta

from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    field_validator,
    model_validator,
)


def validate_event_timestamp(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    normalized = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if normalized > datetime.now(UTC) + timedelta(minutes=5):
        raise ValueError("Telemetry timestamp is too far in the future")
    return normalized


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


class TelemetryPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message_id: str | None = Field(default=None, max_length=64)
    site_id: str | None = Field(default=None, max_length=100)
    gateway_id: str = Field(min_length=1, max_length=100)
    device_id: str = Field(min_length=1, max_length=100)
    timestamp: datetime | None = None
    sample_count: int | None = Field(default=None, ge=1, le=10_000)
    values: dict[str, float] = Field(default_factory=dict)
    actuators: dict[Literal["fan", "light"], bool] = Field(default_factory=dict)
    command_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    command_status: Literal["confirmed", "failed"] | None = None
    command_error: str | None = Field(default=None, max_length=500)

    _validate_timestamp = field_validator("timestamp")(validate_event_timestamp)

    @field_validator("values")
    @classmethod
    def validate_values(cls, values: dict[str, float]) -> dict[str, float]:
        ranges = {
            "temperature": (-50.0, 125.0),
            "humidity": (0.0, 100.0),
            "illuminance": (0.0, 200_000.0),
            "light": (0.0, 200_000.0),
            "motion": (0.0, 1.0),
        }
        for sensor_type, value in values.items():
            if sensor_type not in ranges:
                raise ValueError(f"Unsupported sensor type: {sensor_type}")
            minimum, maximum = ranges[sensor_type]
            if not minimum <= value <= maximum:
                raise ValueError(f"{sensor_type} is outside its physical range")
        return values


class EspSensorPayload(BaseModel):
    """One ESP32 sensor reading published on a home telemetry topic."""

    model_config = ConfigDict(extra="ignore")

    value: StrictBool | StrictFloat | StrictInt
    timestamp: datetime | None = None

    _validate_timestamp = field_validator("timestamp")(validate_event_timestamp)


class AlertPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    device_id: str | None = Field(default=None, max_length=100)
    type: str = Field(default="unknown", min_length=1, max_length=80)
    severity: Literal["info", "warning", "critical"] = "warning"
    message: str = Field(default="Alert received from gateway", min_length=1, max_length=2_000)


class EspStatePayload(BaseModel):
    """State/ACK published by an ESP32 on ``home/v1/.../state/#``."""

    model_config = ConfigDict(extra="ignore")

    device: Literal["fan", "led"] | None = None
    state: bool | int | str | None = None
    value: bool | None = None
    mode: Literal["auto", "manual"] | None = None
    auto_mode: bool | None = None
    success: bool | None = None
    timestamp: datetime | None = None
    command_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    command_status: Literal["confirmed", "failed"] | None = None
    command_error: str | None = Field(default=None, max_length=500)

    _validate_timestamp = field_validator("timestamp")(validate_event_timestamp)

    @model_validator(mode="after")
    def validate_command_correlation(self) -> "EspStatePayload":
        if (self.command_id is None) != (self.command_status is None):
            raise ValueError("command_id and command_status must be provided together")
        return self
