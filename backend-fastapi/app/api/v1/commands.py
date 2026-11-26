"""Read-only command audit endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.v1.dependencies import CurrentUser
from app.core.database import get_db
from app.models import DeviceCommand
from app.schemas.device import DeviceCommandOut


router = APIRouter()


@router.get("", response_model=list[DeviceCommandOut], tags=["commands"])
def list_commands(
    current_user: CurrentUser,
    device_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[DeviceCommandOut]:
    query = db.query(DeviceCommand)
    if device_id:
        query = query.filter(DeviceCommand.device_id == device_id)
    return query.order_by(DeviceCommand.created_at.desc()).limit(limit).all()


@router.get("/{command_id}", response_model=DeviceCommandOut, tags=["commands"])
def get_command(
    command_id: str,
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> DeviceCommandOut:
    command = db.get(DeviceCommand, command_id)
    if command is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Command not found",
        )
    return command
