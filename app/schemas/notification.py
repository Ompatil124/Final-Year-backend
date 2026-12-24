from typing import List
from datetime import datetime
from pydantic import BaseModel


class NotificationResponse(BaseModel):
    id: str
    title: str
    body: str
    time: str
    tone: str
    icon: str
    isRead: bool

    class Config:
        from_attributes = True


class NotificationsListResponse(BaseModel):
    unreadCount: int
    notifications: List[NotificationResponse]
