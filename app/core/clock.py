"""India time for everything a person sees and for the daily queue reset.

Hosting servers run on UTC, so the server's own clock must never be used for these.
A fixed offset is enough: India has no daylight saving.
"""
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now_ist() -> datetime:
    return datetime.now(IST)


def to_ist(moment: datetime) -> datetime:
    """Converts a database time (UTC; naive values are taken as UTC) to India time."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(IST)
