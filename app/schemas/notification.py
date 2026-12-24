import base64
import re
from urllib.parse import urlsplit
from typing import List
from datetime import datetime
from pydantic import BaseModel, Field, field_validator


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


# The server sends requests to these addresses, so accept only the browsers' real
# push services. Anything else could aim our server at someone else's (or an internal) one.
_PUSH_HOSTS = re.compile(
    r"^(fcm\.googleapis\.com|jmt17\.google\.com|updates\.push\.services\.mozilla\.com"
    r"|web\.push\.apple\.com|[a-z0-9-]+\.notify\.windows\.com)$"
)


def _b64_length(value: str) -> int:
    try:
        return len(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
    except ValueError:
        return -1


class PushKeys(BaseModel):
    p256dh: str = Field(max_length=128)
    auth: str = Field(max_length=64)

    @field_validator("p256dh")
    @classmethod
    def check_p256dh(cls, v: str) -> str:
        if _b64_length(v) != 65:
            raise ValueError("Invalid push key")
        return v

    @field_validator("auth")
    @classmethod
    def check_auth(cls, v: str) -> str:
        if _b64_length(v) != 16:
            raise ValueError("Invalid push key")
        return v


class PushSubscriptionIn(BaseModel):
    """What the browser's PushSubscription.toJSON() returns."""
    endpoint: str = Field(max_length=1024)
    keys: PushKeys

    @field_validator("endpoint")
    @classmethod
    def check_endpoint(cls, v: str) -> str:
        url = urlsplit(v)
        if url.scheme != "https" or url.netloc != url.hostname or not _PUSH_HOSTS.match(url.hostname or ""):
            raise ValueError("Unknown push service")
        return v
