from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.schemas.device import DeviceCommandOut, DeviceCreate
from app.schemas.telemetry import AlertPayload, EspStatePayload, TelemetryPayload
from app.schemas.user import ChangePasswordRequest, UserCreate, UserUpdate


def test_password_policy_accepts_strong_password() -> None:
    user = UserCreate(email="owner@example.com", password="StrongPass123")
    assert user.email == "owner@example.com"


@pytest.mark.parametrize("password", ["short", "alllowercase1", "ALLUPPERCASE1", "NoDigitsHere"])
def test_password_policy_rejects_weak_password(password: str) -> None:
    with pytest.raises(ValidationError):
        UserCreate(email="owner@example.com", password=password)


def test_optional_password_can_be_omitted() -> None:
    assert UserUpdate(is_active=False).password is None
    request = ChangePasswordRequest(
        current_password="OldPassword1",
        new_password="NewPassword2",
    )
    assert request.new_password == "NewPassword2"


def test_device_identifiers_are_topic_safe() -> None:
    device = DeviceCreate(id="stm32-bedroom-01", gateway_id="pi-gateway-01", name="Bedroom")
    assert device.id == "stm32-bedroom-01"
    with pytest.raises(ValidationError):
        DeviceCreate(id="../../invalid", name="Invalid")


def test_telemetry_rejects_unknown_and_out_of_range_values() -> None:
    valid = TelemetryPayload(
        gateway_id="pi-gateway-01",
        device_id="stm32-bedroom-01",
        values={"temperature": 28.5, "humidity": 70.0},
    )
    assert valid.values["temperature"] == 28.5

    with pytest.raises(ValidationError):
        TelemetryPayload(
            gateway_id="pi-gateway-01",
            device_id="stm32-bedroom-01",
            values={"humidity": 140.0},
        )
    with pytest.raises(ValidationError):
        TelemetryPayload(
            gateway_id="pi-gateway-01",
            device_id="stm32-bedroom-01",
            values={"arbitrary": 1.0},
        )


def test_telemetry_rejects_future_timestamp_and_invalid_command_id() -> None:
    with pytest.raises(ValidationError):
        TelemetryPayload(
            gateway_id="pi-gateway-01",
            device_id="stm32-bedroom-01",
            timestamp=datetime.now(UTC) + timedelta(hours=1),
        )
    with pytest.raises(ValidationError):
        TelemetryPayload(
            gateway_id="pi-gateway-01",
            device_id="stm32-bedroom-01",
            command_id="not-a-command-id",
            command_status="confirmed",
        )


def test_alert_and_command_output_contracts() -> None:
    alert = AlertPayload(type="overheat", severity="warning", message="Temperature high")
    assert alert.type == "overheat"
    command = DeviceCommandOut(
        id="a" * 32,
        device_id="stm32-bedroom-01",
        requested_by=1,
        target="fan",
        action="turn_on",
        status="accepted",
        error=None,
        created_at=datetime.now(UTC),
        completed_at=None,
    )
    assert command.status == "accepted"


def test_esp_ack_requires_complete_command_correlation() -> None:
    ack = EspStatePayload(
        device="led",
        value=True,
        command_id="a" * 32,
        command_status="confirmed",
    )
    assert ack.value is True
    with pytest.raises(ValidationError):
        EspStatePayload(device="led", value=True, command_id="a" * 32)
