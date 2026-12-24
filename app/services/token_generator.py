import secrets
from datetime import datetime
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def local_day_start() -> datetime:
    """Midnight today in the server's local timezone (tz-aware). Queues and token numbers reset daily."""
    return datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)


async def lock_service_queue(db: AsyncSession, service_id: str) -> None:
    """
    Per-service advisory lock, held until the caller commits. Take it before reading
    today's tokens: two simultaneous joins then never see the same highest number.
    """
    if db.get_bind().dialect.name == "postgresql":
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:sid))"), {"sid": service_id})


def make_token_codes(prefix: str, sequence_number: int) -> tuple[str, str]:
    """Token code (e.g. A-025) and a random pass reference (e.g. CQ-9842-8821-2026)."""
    return (
        f"{prefix}-{sequence_number:03d}",
        f"CQ-{1000 + secrets.randbelow(9000)}-{1000 + secrets.randbelow(9000)}-{datetime.now().year}",
    )
