"""
Grace period / no-show lifecycle.

  SERVING --(staff: no-show)--> GRACE_PERIOD (REPORT_WINDOW_MINS to reach the counter)
  GRACE_PERIOD --(citizen: extend, once up to MAX_GRACE_MINS total)--> GRACE_PERIOD
  GRACE_PERIOD --(staff: recall)--> SERVING
  GRACE_PERIOD --(expiry job)--> CANCELLED  ("missed token")

  Queues reset daily: any token still active from a previous day is cancelled by
  the same job ("expired at end of day"), so stale passes never linger.

  The job does not poll. It sleeps until the next grace window ends (or midnight),
  because constant polling would keep the Neon database awake around the clock and
  use up its free compute hours. Anything that starts or moves a grace window must
  call wake_expiry_loop() after its commit.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select

from app.core.clock import now_ist, to_ist
from app.core.database import async_session_maker, read_session_maker
from app.models.notification import Notification
from app.models.queue_token import QueueToken, TokenStatus
from app.services.push import push_to_user
from app.services.token_generator import local_day_start
from app.ws.connection_manager import push_queue_update, ws_manager

REPORT_WINDOW_MINS = 3
EXTENSION_MINS = 5
MAX_GRACE_MINS = REPORT_WINDOW_MINS + EXTENSION_MINS
RETRY_SECS = 30      # after a failed check
MIN_WAIT_SECS = 2    # e.g. a colleague is recalling an overdue token at this moment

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
    if token.grace_expiry <= datetime.now(timezone.utc):
        raise ValueError("Your grace period is already over. Please join the queue again")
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
                (QueueToken.status == TokenStatus.GRACE_PERIOD) & (QueueToken.grace_expiry <= now),
                QueueToken.status.in_(ACTIVE_STATUSES) & (QueueToken.joined_at < local_day_start()),
            ))
            # Skip a token someone is recalling or extending right now; also stops two
            # running backends from both cancelling (and notifying about) the same one.
            .with_for_update(skip_locked=True)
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
            if t.joined_at >= local_day_start():  # no phone alerts at midnight for yesterday's tokens
                push_to_user(t.user_id, messages[t.id], "Please join the queue again.", tag=t.id)
        return len(expired)


_wake = asyncio.Event()


def wake_expiry_loop() -> None:
    """Makes the expiry loop look again now. Call after committing a grace change."""
    _wake.set()


def wake_if_overdue(tokens) -> None:
    """
    Safety net for pages that load tokens anyway: a grace window started by another
    backend (a developer's PC sharing the database) has no timer in this process.
    """
    now = datetime.now(timezone.utc)
    if any(t.status == TokenStatus.GRACE_PERIOD and t.grace_expiry and t.grace_expiry <= now for t in tokens):
        wake_expiry_loop()


async def _next_grace_expiry() -> datetime | None:
    async with read_session_maker() as db:
        return (await db.execute(
            select(func.min(QueueToken.grace_expiry)).where(QueueToken.status == TokenStatus.GRACE_PERIOD)
        )).scalar()


def seconds_until_next_check(next_expiry: datetime | None, now: datetime | None = None) -> float:
    """Time to the next grace expiry, or to just after midnight in India if that is sooner."""
    now = to_ist(now) if now else now_ist()
    midnight = now.replace(hour=0, minute=0, second=1, microsecond=0) + timedelta(days=1)
    due = min(midnight, next_expiry) if next_expiry else midnight
    return max(MIN_WAIT_SECS, (due - now).total_seconds())


async def token_expiry_loop() -> None:
    # ponytail: in-process timer; with multiple workers each runs one (harmless but redundant).
    # Move to a single scheduler / pg_cron if the backend is ever scaled out.
    # The first pass also clears whatever expired while the server was asleep or restarting.
    while True:
        _wake.clear()  # before the check, so a change made during it is not missed
        try:
            await expire_tokens_once()
            wait = seconds_until_next_check(await _next_grace_expiry())
        except Exception:
            log.exception("Token expiry check failed; trying again in %s s", RETRY_SECS)
            wait = RETRY_SECS
        try:
            await asyncio.wait_for(_wake.wait(), timeout=wait)
        except asyncio.TimeoutError:
            pass
