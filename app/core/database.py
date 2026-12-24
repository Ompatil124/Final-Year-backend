import asyncio
import logging
from typing import AsyncGenerator

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, joinedload

from app.core.config import settings


def _build_connect_args() -> dict:
    """
    Build driver-specific connection arguments.
    - NeonDB / any PostgreSQL (asyncpg): requires SSL
    - SQLite: requires check_same_thread=False
    """
    url = settings.DATABASE_URL
    if url.startswith("sqlite"):
        return {"check_same_thread": False}
    if "asyncpg" in url:
        # NeonDB (Neon Serverless Postgres) mandates SSL on all connections.
        # asyncpg accepts ssl as a connect_arg.
        return {"ssl": "require"}
    return {}


def get_sync_database_url() -> str:
    """
    Return a synchronous PostgreSQL URL (psycopg2) for Alembic migrations.
    Swaps asyncpg -> psycopg2 and always appends sslmode=require for NeonDB.
    """
    url = settings.DATABASE_URL
    # asyncpg -> psycopg2 driver prefix
    url = url.replace("postgresql+asyncpg", "postgresql+psycopg2")
    url = url.replace("postgresql+asyncio", "postgresql+psycopg2")

    if url.startswith("postgresql+psycopg2"):
        # Strip any existing query string, then force sslmode=require
        base = url.split("?")[0]
        url = f"{base}?sslmode=require"

    return url


# A page load uses about 6 at once (4 calls, the live socket, the expiry sweep). Opening an
# extra one takes seconds, so keep enough ready. Use Neon's "-pooler" address with this.
POOL_SIZE = 8

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.SQL_ECHO,
    hide_parameters=True,        # Keep bound values (password hashes, emails) out of logs and errors
    connect_args=_build_connect_args(),
    # No pre-ping: it costs an extra round trip on every request.
    # keep_pool_warm() below replaces dead connections instead.
    pool_pre_ping=False,
    pool_recycle=1800,
    # Reuse the most recently used connection: each connection has to prepare every
    # statement once (extra round trips), so rotating through them keeps them all cold.
    pool_use_lifo=True,
    pool_size=POOL_SIZE,               
    max_overflow=7,
    future=True,
)

async_session_maker = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


# Same connection pool, but without BEGIN/COMMIT: saves two round trips per read.
read_session_maker = async_sessionmaker(
    engine.execution_options(isolation_level="AUTOCOMMIT"),
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    pass


async def get_db(request: Request) -> AsyncGenerator[AsyncSession, None]:
    """
    Dependency for obtaining async DB session per request.
    GET requests get a read-only style session: GET handlers must not write.
    """
    if request.method == "GET":
        async with read_session_maker() as session:
            yield session
        return

    async with async_session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def _warm_one(all_open: asyncio.Barrier) -> None:
    from app.models.queue_token import QueueToken, TokenStatus
    from app.models.user import User

    try:
        async with read_session_maker() as session:
            # The first use of each enum column (role, token status, organization type)
            # makes the driver look the type up: seconds per connection from India.
            # These two empty reads get that done before anyone is waiting.
            await session.execute(select(User).where(User.id == ""))
            await session.execute(
                select(QueueToken).options(joinedload(QueueToken.organization))
                .where(QueueToken.id == "", QueueToken.status.in_([TokenStatus.WAITING]))
            )
            await all_open.wait()  # hold it, so every task gets a different connection
    except Exception:
        await all_open.abort()
        raise


async def keep_pool_warm(interval_secs: int = 240) -> None:
    """Opens the pooled connections at startup, then keeps them alive and ready."""
    while True:
        barrier = asyncio.Barrier(POOL_SIZE)
        results = await asyncio.gather(*[_warm_one(barrier) for _ in range(POOL_SIZE)], return_exceptions=True)
        if any(isinstance(r, Exception) for r in results):
            logging.getLogger("civicqueue").warning("Some database connections could not be warmed; retrying soon")
        await asyncio.sleep(interval_secs)
