from datetime import datetime, timezone
from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy import delete, desc, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import to_ist
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.notification import Notification
from app.models.push_subscription import PushSubscription
from app.models.user import User
from app.schemas.notification import NotificationResponse, NotificationsListResponse, PushSubscriptionIn
from app.services.push import PUBLIC_KEY

router = APIRouter(prefix="/notifications", tags=["Notifications"])


MAX_BROWSERS_PER_USER = 5


def _relative_time(created_at: datetime) -> str:
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    mins = int((datetime.now(timezone.utc) - created_at).total_seconds() // 60)
    if mins < 5:
        return "Just now"
    if mins < 60:
        return f"{mins} min ago"
    if mins < 24 * 60:
        return f"{mins // 60} hr ago"
    return to_ist(created_at).strftime("%d %b")


@router.get("", response_model=NotificationsListResponse)
async def list_notifications(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Returns the user's notification list and unread count."""
    query = (
        select(Notification)
        .where(Notification.user_id == current_user.id)
        .order_by(desc(Notification.created_at))
    )
    result = await db.execute(query)
    notifications = result.scalars().all()

    unread_count = sum(not n.is_read for n in notifications)

    response_items = []
    for n in notifications:
        response_items.append(NotificationResponse(
            id=n.id,
            title=n.title,
            body=n.body,
            time=_relative_time(n.created_at),
            tone=n.tone,
            icon=n.icon_name,
            isRead=n.is_read
        ))

    return NotificationsListResponse(
        unreadCount=unread_count,
        notifications=response_items
    )


@router.patch("/mark-all-read")
async def mark_all_notifications_read(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Marks all notifications as read for the authenticated user."""
    stmt = (
        update(Notification)
        .where(Notification.user_id == current_user.id, Notification.is_read == False)
        .values(is_read=True)
    )
    await db.execute(stmt)
    await db.commit()
    return {"message": "All notifications marked as read", "unreadCount": 0}


@router.get("/push-key")
async def push_key():
    """The public key a browser needs to subscribe to call alerts. Public by design."""
    return {"publicKey": PUBLIC_KEY}


@router.post("/push-subscription")
async def save_push_subscription(
    payload: PushSubscriptionIn,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Sends this browser's call alerts to the signed-in user, taking it over from anyone before."""
    values = {
        "user_id": current_user.id,
        "p256dh": payload.keys.p256dh,
        "auth": payload.keys.auth,
        "created_at": datetime.now(timezone.utc),
    }
    await db.execute(
        insert(PushSubscription).values(endpoint=payload.endpoint, **values)
        .on_conflict_do_update(index_elements=["endpoint"], set_=values)
    )
    # Keep only the newest few, so one account can't make every call fan out widely.
    newest = (
        select(PushSubscription.id).where(PushSubscription.user_id == current_user.id)
        .order_by(desc(PushSubscription.created_at)).limit(MAX_BROWSERS_PER_USER)
    )
    await db.execute(delete(PushSubscription).where(
        PushSubscription.user_id == current_user.id, PushSubscription.id.not_in(newest)
    ))
    return {"message": "Call alerts are on"}
