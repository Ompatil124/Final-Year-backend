"""
Grace period / no-show lifecycle.

  SERVING --(staff: no-show)--> GRACE_PERIOD (REPORT_WINDOW_MINS to reach the counter)
  GRACE_PERIOD --(citizen: extend, once up to MAX_GRACE_MINS total)--> GRACE_PERIOD
  GRACE_PERIOD --(staff: recall)--> SERVING
  GRACE_PERIOD --(expiry job)--> CANCELLED  ("missed token")

  Queues reset daily: any token still active from a previous day is cancelled by
  the same job ("expired at end of day"), so stale passes never linger.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select

from app.core.database import async_session_maker
from app.models.notification import Notification
from app.models.queue_token import QueueToken, TokenStatus
from app.services.token_generator import local_day_start
from app.ws.connection_manager import push_queue_update, ws_manager

REPORT_WINDOW_MINS = 3
EXTENSION_MINS = 5
MAX_GRACE_MINS = REPORT_WINDOW_MINS + EXTENSION_MINS
SWEEP_INTERVAL_SECS = 30

log = logging.getLogger(__name__)


def start_grace(token: QueueToken) -> None:
    now = datetime.now(timezone.utc)
    token.status = TokenStatus.GRACE_PERIOD
    token.called_at = now  # grace window is measured from the no-show mark
    token.grace_expiry = now + timedelta(minutes=REPORT_WINDOW_MINS)


def extend_grace(token: QueueToken, minutes: int) -> datetime:
    """Extends grace, capped at MAX_GRACE_MINS after the no-show was marked."""
    if token.status != TokenStatus.GRACE_PERIOD or token.grace_expiry is None or token.called_at is None:
        raise ValueError("Grace can only be extended after your token was called and you were marked absent")
    cap = token.called_at + timedelta(minutes=MAX_GRACE_MINS)
    new_expiry = min(token.grace_expiry + timedelta(minutes=max(1, min(minutes, EXTENSION_MINS))), cap)
    if new_expiry <= token.grace_expiry:
        raise ValueError("Maximum grace extension already used")
    token.grace_expiry = new_expiry
    return new_expiry


ACTIVE_STATUSES = [TokenStatus.WAITING, TokenStatus.NEXT, TokenStatus.SERVING, TokenStatus.GRACE_PERIOD]


async def expire_tokens_once() -> int:
    """
    Cancels (a) grace-period tokens whose window has passed and (b) any token
    still active from a previous day. Returns how many were expired.
    """
    now = datetime.now(timezone.utc)
    async with async_session_maker() as db:
        expired = (await db.execute(
            select(QueueToken).where(or_(
                (QueueToken.status == TokenStatus.GRACE_PERIOD) & (QueueToken.grace_expiry < now),
                QueueToken.status.in_(ACTIVE_STATUSES) & (QueueToken.joined_at < local_day_start()),
            ))
        )).scalars().all()

        messages = {}
        for t in expired:
            stale_day = t.joined_at < local_day_start()
            if stale_day:
                title = f"Token {t.token_code} expired at end of day."
                body = "Queues reset every day. Please join again if you still need this service."
            else:
                title = f"Token {t.token_code} was missed."
                body = "You did not report to the counter within the grace period. Please join the queue again."
            messages[t.id] = title
            t.status = TokenStatus.CANCELLED
            t.completed_at = now
            db.add(Notification(user_id=t.user_id, title=title, body=body, icon_name="Clock3", tone="brown"))
        await db.commit()

        for sid in {t.service_id for t in expired}:
            await push_queue_update(db, sid, {"event": "QUEUE_UPDATED", "serviceId": sid})
        for t in expired:
            await ws_manager.send_personal_message({
                "event": "TOKEN_MISSED",
                "tokenCode": t.token_code,
                "message": messages[t.id],
            }, t.user_id)
        return len(expired)


async def token_expiry_loop() -> None:
    # ponytail: in-process loop; with multiple workers each runs it (harmless but redundant).
    # Move to a single scheduler / pg_cron if the backend is ever scaled out.
    while True:
        try:
            await expire_tokens_once()
        except Exception:
            log.exception("Token expiry sweep failed")
        await asyncio.sleep(SWEEP_INTERVAL_SECS)
