"""Administrative alert read APIs."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.v1.dependencies import AdminUser
from app.api.v1.deps import get_db
from app.models.entities import Alert
from app.schemas.telemetry import AlertOut

router = APIRouter()


@router.get("", response_model=list[AlertOut], tags=["alerts"])
def list_alerts(
    current_user: AdminUser,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[AlertOut]:
    """List recent system alerts (admin only)."""
    return db.query(Alert).order_by(Alert.created_at.desc()).limit(limit).all()
