import asyncio
import json
import time

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from app.core.database import read_session_maker
from app.core.deps import STAFF_ROLES
from app.core.security import decode_access_token
from app.models.user import User
from app.ws.connection_manager import STAFF_ROOM, ws_manager

router = APIRouter()

POLICY_VIOLATION = 1008
AUTH_TIMEOUT_SECS = 10


@router.websocket("/ws/queue")
async def websocket_queue_endpoint(
    websocket: WebSocket,
    service_id: str = Query("general", max_length=64)
):
    """
    WebSocket endpoint for real-time queue synchronization.
    Clients connect to ws://host/ws/queue?service_id=<id> and must send
    {"event": "AUTH", "token": "<JWT>"} first. The token is never in the URL,
    because URLs end up in server logs.
    """
    await websocket.accept()
    try:
        first = json.loads(await asyncio.wait_for(websocket.receive_text(), timeout=AUTH_TIMEOUT_SECS))
    except WebSocketDisconnect:
        return
    except (asyncio.TimeoutError, json.JSONDecodeError):
        first = None
    token = first.get("token") if isinstance(first, dict) and first.get("event") == "AUTH" else None

    payload = decode_access_token(token) if isinstance(token, str) else None
    if not payload or "sub" not in payload:
        # Every page sits behind login, so unauthenticated sockets are refused.
        await websocket.close(code=POLICY_VIOLATION)
        return

    # Take the role from the database, not the token, so a deleted or demoted
    # account loses access at its next connection.
    async with read_session_maker() as session:
        user = (await session.execute(select(User).where(User.id == payload["sub"]))).scalar_one_or_none()
    if not user:
        await websocket.close(code=POLICY_VIOLATION)
        return

    user_id = user.id
    if user.role.value.lower() in STAFF_ROLES:
        service_id = STAFF_ROOM
    elif service_id == STAFF_ROOM:
        # Only staff may listen to the staff room.
        service_id = "general"

    # The socket must not outlive the token it was opened with.
    expires_at = float(payload.get("exp", 0)) or None

    await ws_manager.connect(websocket, user_id=user_id, service_id=service_id)
    try:
        await websocket.send_text(json.dumps({
            "event": "CONNECTED",
            "message": "Connected to CivicQueue Real-time Stream",
            "userId": user_id,
            "serviceId": service_id
        }))

        while True:
            timeout = None
            if expires_at is not None:
                timeout = expires_at - time.time()
                if timeout <= 0:
                    await websocket.close(code=POLICY_VIOLATION)
                    return
            try:
                data_text = await asyncio.wait_for(websocket.receive_text(), timeout=timeout)
            except asyncio.TimeoutError:
                await websocket.close(code=POLICY_VIOLATION)
                return

            try:
                data = json.loads(data_text)
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict):
                continue
            event = data.get("event")

            # Handle ping/pong heartbeat
            if event == "PING":
                await websocket.send_text(json.dumps({"event": "PONG"}))

            # Echo chat messages back to the sender's own sockets
            elif event == "CHAT_SEND":
                await ws_manager.send_personal_message({
                    "event": "CHAT_RECEIVE",
                    "sender": "user",
                    "text": str(data.get("text", ""))[:1000],
                    "time": str(data.get("time", "Just now"))[:20],
                }, user_id)

    except WebSocketDisconnect:
        pass
    finally:
        ws_manager.disconnect(websocket, user_id=user_id, service_id=service_id)
