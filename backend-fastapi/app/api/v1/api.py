"""
API v1 router aggregator.

All version-1 routers are mounted here and then included in the main FastAPI app.
"""

from fastapi import APIRouter

from app.api.v1 import alerts, auth, commands, devices, sensors, users

api_router = APIRouter()

api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(devices.router, prefix="/devices", tags=["devices"])
api_router.include_router(commands.router, prefix="/commands", tags=["commands"])
api_router.include_router(sensors.router, prefix="/sensors", tags=["sensors"])
api_router.include_router(alerts.router, prefix="/alerts", tags=["alerts"])
