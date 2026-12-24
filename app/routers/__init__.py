from app.routers.auth import router as auth_router
from app.routers.services import router as services_router
from app.routers.queue import router as queue_router
from app.routers.history import router as history_router
from app.routers.notifications import router as notifications_router
from app.routers.support import router as support_router
from app.routers.admin import router as admin_router
from app.routers.ai_copilot import router as ai_copilot_router

__all__ = [
    "auth_router",
    "services_router",
    "queue_router",
    "history_router",
    "notifications_router",
    "support_router",
    "admin_router",
    "ai_copilot_router",
]
