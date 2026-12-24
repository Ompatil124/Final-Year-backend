import asyncio
import json
import logging
from typing import Dict, List, Set
from fastapi import WebSocket


class ConnectionManager:
    """Manages active WebSocket connections across rooms and users."""
    def __init__(self):
        # user_id -> Set of WebSockets
        self.active_user_connections: Dict[str, Set[WebSocket]] = {}
        # service_id -> Set of WebSockets
        self.service_rooms: Dict[str, Set[WebSocket]] = {}
        # session_id -> Set of WebSockets for live chat
        self.chat_rooms: Dict[str, Set[WebSocket]] = {}
        # Global connection pool
        self.all_connections: Set[WebSocket] = set()

    async def connect(self, websocket: WebSocket, user_id: str = "anonymous", service_id: str = "general"):
        self.all_connections.add(websocket)

        if user_id not in self.active_user_connections:
            self.active_user_connections[user_id] = set()
        self.active_user_connections[user_id].add(websocket)

        if service_id not in self.service_rooms:
            self.service_rooms[service_id] = set()
        self.service_rooms[service_id].add(websocket)

    def disconnect(self, websocket: WebSocket, user_id: str = "anonymous", service_id: str = "general"):
        self.all_connections.discard(websocket)
        if user_id in self.active_user_connections:
            self.active_user_connections[user_id].discard(websocket)
            if not self.active_user_connections[user_id]:
                del self.active_user_connections[user_id]
        if service_id in self.service_rooms:
            self.service_rooms[service_id].discard(websocket)
            if not self.service_rooms[service_id]:
                del self.service_rooms[service_id]

    async def send_personal_message(self, message: dict, user_id: str):
        if user_id in self.active_user_connections:
            msg_str = json.dumps(message)
            for connection in list(self.active_user_connections[user_id]):
                try:
                    await connection.send_text(msg_str)
                except Exception:
                    self.active_user_connections[user_id].discard(connection)

    async def broadcast_to_service(self, service_id: str, message: dict):
        if service_id in self.service_rooms:
            msg_str = json.dumps(message)
            for connection in list(self.service_rooms[service_id]):
                try:
                    await connection.send_text(msg_str)
                except Exception:
                    self.service_rooms[service_id].discard(connection)

    async def broadcast_global(self, message: dict):
        msg_str = json.dumps(message)
        for connection in list(self.all_connections):
            try:
                await connection.send_text(msg_str)
            except Exception:
                self.all_connections.discard(connection)


ws_manager = ConnectionManager()

# Room that every Staff/Administrator socket joins (see queue_socket.py)
STAFF_ROOM = "staff"


_background_pushes: set = set()


async def _push_queue_update_now(service_id: str, message: dict, exclude_user_id: str | None):
    from sqlalchemy import select
    from app.core.database import async_session_maker
    from app.models.queue_token import QueueToken, TokenStatus

    active = [TokenStatus.WAITING, TokenStatus.NEXT, TokenStatus.SERVING, TokenStatus.GRACE_PERIOD]
    try:
        async with async_session_maker() as session:
            user_ids = (await session.execute(
                select(QueueToken.user_id).distinct()
                .where(QueueToken.service_id == service_id, QueueToken.status.in_(active))
            )).scalars().all()
        for uid in user_ids:
            if uid != exclude_user_id:
                await ws_manager.send_personal_message(message, uid)
        await ws_manager.broadcast_to_service(STAFF_ROOM, message)
    except Exception:
        logging.getLogger("civicqueue").exception("Queue update push failed for %s", service_id)


async def push_queue_update(db, service_id: str, message: dict, exclude_user_id: str | None = None):
    """
    Push a queue change only to the people it affects: users holding an active
    token in this service (their position/now-serving changed) and the staff room.

    Runs in the background with its own session, so the HTTP response does not
    wait for the lookup and the socket sends. `db` is kept for the call sites
    but not used: the request's session may be closed by the time this runs.
    """
    task = asyncio.create_task(_push_queue_update_now(service_id, message, exclude_user_id))
    _background_pushes.add(task)
    task.add_done_callback(_background_pushes.discard)
