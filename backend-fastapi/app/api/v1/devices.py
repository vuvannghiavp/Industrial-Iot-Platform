"""
Device endpoints.

- GET    /api/v1/devices          -> list all devices
- POST   /api/v1/devices          -> create a new device
- GET    /api/v1/devices/{device_id} -> get a single device
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.v1.deps import get_db, get_current_user
from app.models.entities import Device, User
from app.schemas.device import DeviceCreate, DeviceOut

router = APIRouter()


@router.get("", response_model=list[DeviceOut], tags=["devices"])
def list_devices(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[DeviceOut]:
    """List all registered devices."""
    return db.query(Device).all()


@router.post("", response_model=DeviceOut, status_code=status.HTTP_201_CREATED, tags=["devices"])
def create_device(
    device_in: DeviceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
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
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DeviceOut:
    """Get a single device by ID."""
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Device not found",
        )
    return device