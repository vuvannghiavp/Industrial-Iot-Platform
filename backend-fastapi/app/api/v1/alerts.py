"""Administrative alert read APIs."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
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


@router.post("/{alert_id}/acknowledge", response_model=AlertOut, tags=["alerts"])
def acknowledge_alert(
    alert_id: int,
    current_user: AdminUser,
    db: Session = Depends(get_db),
) -> AlertOut:
    """Mark an alert as read without claiming that its cause is resolved."""
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Alert not found",
        )
    alert.acknowledged = True
    db.commit()
    db.refresh(alert)
    return alert
