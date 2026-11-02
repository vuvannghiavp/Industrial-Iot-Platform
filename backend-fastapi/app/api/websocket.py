from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from app.core.database import SessionLocal
from app.core.security import decode_token
from app.models import User

router = APIRouter(tags=["realtime"])


@router.websocket("/ws/telemetry")
async def telemetry_websocket(websocket: WebSocket) -> None:
    """Authenticated stream of MQTT telemetry and alert events.

    Authenticate with the `bearer` WebSocket subprotocol followed by the access JWT.
    """
    offered_protocols = [
        protocol.strip()
        for protocol in websocket.headers.get("sec-websocket-protocol", "").split(",")
        if protocol.strip()
    ]
    token = offered_protocols[1] if len(offered_protocols) == 2 and offered_protocols[0] == "bearer" else ""
    try:
        payload = decode_token(token)
        with SessionLocal() as db:
            user = db.get(User, int(payload["sub"]))
            if user is None or not user.is_active or payload.get("tv") != user.token_version:
                raise ValueError("Inactive or unknown user")
            role = user.role
    except Exception:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    manager = websocket.app.state.websocket_manager
    await manager.connect(websocket, role=role, subprotocol="bearer")
    try:
        while True:
            # Keeping a receive loop allows clients to send ping messages and
            # makes disconnect detection immediate; no client data is trusted.
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
