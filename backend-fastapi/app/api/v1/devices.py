"""
Device endpoints.

- GET    /api/v1/devices          -> list all devices
- POST   /api/v1/devices          -> create a new device (admin)
- GET    /api/v1/devices/{device_id} -> get a single device
- PATCH  /api/v1/devices/{device_id} -> edit a device (admin)
- DELETE /api/v1/devices/{device_id} -> delete a device (admin)
- POST   /api/v1/devices/{device_id}/control -> send an actuator command
"""

from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.v1.dependencies import AdminUser, CurrentUser
from app.api.v1.deps import get_db
from app.models.entities import Alert, Device, DeviceCommand, SensorReading
from app.schemas.device import (
    DeviceControlCommand,
    DeviceControlResult,
    DeviceLightModeCommand,
    DeviceLightModeResult,
    DeviceCreate,
    DeviceOut,
    DeviceUpdate,
)

router = APIRouter()


def publish_tracked_command(
    *,
    device: Device,
    payload: dict[str, str],
    target: str,
    action: str,
    request: Request,
    current_user: object,
    db: Session,
) -> DeviceCommand:
    """Persist a command before publishing so crashes remain auditable."""
    command = DeviceCommand(
        id=uuid4().hex,
        device_id=device.id,
        requested_by=current_user.id,
        target=target,
        action=action,
        status="accepted",
    )
    db.add(command)
    db.commit()

    mqtt_service = request.app.state.mqtt
    if not mqtt_service.publish_command(
        device,
        {**payload, "command_id": command.id},
    ):
        command.status = "failed"
        command.error = "MQTT service is unavailable"
        command.completed_at = datetime.now(UTC)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MQTT service is unavailable",
        )
    return command


@router.get("", response_model=list[DeviceOut], tags=["devices"])
def list_devices(
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> list[DeviceOut]:
    """List all registered devices."""
    return db.query(Device).all()


@router.post("", response_model=DeviceOut, status_code=status.HTTP_201_CREATED, tags=["devices"])
def create_device(
    device_in: DeviceCreate,
    current_user: AdminUser,
    db: Session = Depends(get_db),
) -> DeviceOut:
    """Register a new device."""
    existing = db.query(Device).filter(Device.id == device_in.id).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Device ID already exists",
        )

    new_device = Device(
        id=device_in.id,
        gateway_id=device_in.gateway_id,
        name=device_in.name,
        kind=device_in.kind,
        is_online=False,
    )
    db.add(new_device)
    db.commit()
    db.refresh(new_device)
    return new_device


@router.get("/{device_id}", response_model=DeviceOut, tags=["devices"])
def get_device(
    device_id: str,
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> DeviceOut:
    """Get a single device by ID."""
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Device not found",
        )
    return device


@router.patch("/{device_id}", response_model=DeviceOut, tags=["devices"])
def update_device(
    device_id: str,
    device_in: DeviceUpdate,
    current_user: AdminUser,
    db: Session = Depends(get_db),
) -> DeviceOut:
    """Update editable device metadata. Hardware state remains telemetry-driven."""
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")

    for field, value in device_in.model_dump(exclude_unset=True).items():
        setattr(device, field, value)
    db.commit()
    db.refresh(device)
    return device


@router.delete("/{device_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["devices"])
def delete_device(
    device_id: str,
    current_user: AdminUser,
    db: Session = Depends(get_db),
) -> None:
    """Delete a device and its retained readings and alerts (admin only)."""
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")

    db.query(Alert).filter(Alert.device_id == device_id).delete(synchronize_session=False)
    db.query(SensorReading).filter(SensorReading.device_id == device_id).delete(
        synchronize_session=False
    )
    db.delete(device)
    db.commit()


@router.post(
    "/{device_id}/control",
    response_model=DeviceControlResult,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["devices"],
)
def control_device(
    device_id: str,
    command: DeviceControlCommand,
    request: Request,
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> DeviceControlResult:
    """Queue an MQTT fan or light command for an online device."""
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    if not device.is_online:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Device is offline; command was not sent",
        )

    tracked_command = publish_tracked_command(
        device=device,
        payload=command.model_dump(),
        target=command.target,
        action=command.action,
        request=request,
        current_user=current_user,
        db=db,
    )

    return DeviceControlResult(
        status="accepted",
        command_id=tracked_command.id,
        device_id=device.id,
        target=command.target,
        action=command.action,
        message="Command accepted and queued for MQTT delivery",
    )


@router.post(
    "/{device_id}/light-mode",
    response_model=DeviceLightModeResult,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["devices"],
)
def set_light_mode(
    device_id: str,
    command: DeviceLightModeCommand,
    request: Request,
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> DeviceLightModeResult:
    """Queue an ESP32 light-mode command (automatic motion sensing or manual)."""
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    if device.kind != "esp32":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Light mode commands are only supported by ESP32 devices",
        )
    if not device.is_online:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Device is offline; command was not sent",
        )

    tracked_command = publish_tracked_command(
        device=device,
        payload={"target": "light_mode", "mode": command.mode},
        target="light_mode",
        action=command.mode,
        request=request,
        current_user=current_user,
        db=db,
    )

    return DeviceLightModeResult(
        status="accepted",
        command_id=tracked_command.id,
        device_id=device.id,
        mode=command.mode,
        message="Light mode command accepted and queued for MQTT delivery",
    )
