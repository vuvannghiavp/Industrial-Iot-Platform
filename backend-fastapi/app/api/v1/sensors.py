"""Read-only sensor telemetry endpoints available to every authenticated role."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import Interval, cast, func, literal
from sqlalchemy.orm import Session

from app.api.v1.dependencies import CurrentUser
from app.api.v1.deps import get_db
from app.models.entities import SensorReading
from app.schemas.telemetry import SensorReadingOut

router = APIRouter()


@router.get("/latest", response_model=list[SensorReadingOut], tags=["sensors"])
def latest_sensor_readings(
    current_user: CurrentUser,
    device_id: str | None = None,
    db: Session = Depends(get_db),
) -> list[SensorReadingOut]:
    """Return the newest reading for each sensor type on every device."""
    query = db.query(SensorReading)
    if device_id:
        query = query.filter(SensorReading.device_id == device_id)
    return (
        query.distinct(SensorReading.device_id, SensorReading.sensor_type)
        .order_by(
            SensorReading.device_id,
            SensorReading.sensor_type,
            SensorReading.time.desc(),
        )
        .all()
    )


@router.get("/history", response_model=list[SensorReadingOut], tags=["sensors"])
def sensor_history(
    current_user: CurrentUser,
    sensor_type: str = Query(alias="type"),
    start_time: int = Query(description="Unix time in seconds"),
    end_time: int = Query(description="Unix time in seconds"),
    interval: Literal["raw", "1m", "5m", "1h", "1d"] = "raw",
    device_id: str | None = None,
    limit: int = Query(default=1000, ge=1, le=5000),
    db: Session = Depends(get_db),
) -> list[SensorReadingOut]:
    """Return persisted readings in the requested time range.

    ``raw`` preserves individual readings; other intervals use TimescaleDB
    ``time_bucket`` and return the average value in each bucket.
    """
    start = datetime.fromtimestamp(start_time, tz=UTC)
    end = datetime.fromtimestamp(end_time, tz=UTC)
    if start >= end:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_time must be earlier than end_time",
        )

    # The dashboard still requests ``light`` as its display category, while
    # the database stores physical illuminance readings under ``illuminance``.
    canonical_sensor_type = "illuminance" if sensor_type == "light" else sensor_type

    filtered_query = (
        db.query(SensorReading)
        .filter(
            SensorReading.sensor_type == canonical_sensor_type,
            SensorReading.time >= start,
            SensorReading.time <= end,
        )
    )
    if device_id:
        filtered_query = filtered_query.filter(SensorReading.device_id == device_id)
    if interval == "raw":
        return filtered_query.order_by(SensorReading.time.asc()).limit(limit).all()

    bucket_widths = {
        "1m": "1 minute",
        "5m": "5 minutes",
        "1h": "1 hour",
        "1d": "1 day",
    }
    bucket = func.time_bucket(
        cast(literal(bucket_widths[interval]), Interval),
        SensorReading.time,
    ).label("time")
    aggregated = (
        filtered_query.with_entities(
            bucket,
            SensorReading.device_id,
            SensorReading.sensor_type,
            func.avg(SensorReading.value).label("value"),
        )
        .group_by(bucket, SensorReading.device_id, SensorReading.sensor_type)
        .order_by(bucket.asc())
        .limit(limit)
        .all()
    )
    return [
        SensorReadingOut(
            time=row.time,
            device_id=row.device_id,
            sensor_type=row.sensor_type,
            value=float(row.value),
        )
        for row in aggregated
    ]
