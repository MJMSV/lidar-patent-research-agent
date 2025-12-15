"""
PostgreSQL database connection and session management.

Uses SQLAlchemy 2.0 async with asyncpg driver.
Also provides raw asyncpg pool for services that need direct access.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from urllib.parse import urlparse, parse_qs

import asyncpg
import structlog
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from src.core.config import settings

logger = structlog.get_logger(__name__)

# Global engine and session factory
_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_asyncpg_pool: asyncpg.Pool | None = None


def get_engine() -> AsyncEngine:
    """Get or create the database engine."""
    global _engine

    if _engine is None:
        _engine = create_async_engine(
            settings.database.url,
            pool_size=settings.database.pool_size,
            max_overflow=settings.database.max_overflow,
            pool_timeout=settings.database.pool_timeout,
            echo=settings.database.echo,
            pool_pre_ping=True,  # Verify connections before use
        )
        logger.info("Database engine created", url=settings.database.url.split("@")[-1])

    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Get or create the session factory."""
    global _session_factory

    if _session_factory is None:
        engine = get_engine()
        _session_factory = async_sessionmaker(
            engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )

    return _session_factory


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """
    Get a database session.

    Usage:
        async for session in get_session():
            # Use session
    """
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def get_session_context() -> AsyncGenerator[AsyncSession, None]:
    """
    Get a database session as context manager.

    Usage:
        async with get_session_context() as session:
            # Use session
    """
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_db() -> None:
    """Initialize the database connection."""
    from sqlalchemy import text

    engine = get_engine()
    async with engine.begin() as conn:
        # Test connection
        await conn.execute(text("SELECT 1"))
    logger.info("Database connection verified")


async def close_db() -> None:
    """Close the database connection."""
    global _engine, _session_factory, _asyncpg_pool

    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
        logger.info("Database connection closed")

    if _asyncpg_pool is not None:
        await _asyncpg_pool.close()
        _asyncpg_pool = None
        logger.info("Asyncpg pool closed")


async def get_pool() -> asyncpg.Pool:
    """
    Get or create raw asyncpg connection pool.

    Used by services that need direct asyncpg access
    (artifact_storage, reflection_service, etc.)
    """
    global _asyncpg_pool

    if _asyncpg_pool is None:
        # Parse SQLAlchemy URL to asyncpg format
        url = settings.database.url
        # Convert postgresql+asyncpg:// to postgresql://
        if "+asyncpg" in url:
            url = url.replace("+asyncpg", "")

        _asyncpg_pool = await asyncpg.create_pool(
            url,
            min_size=2,
            max_size=10,
            command_timeout=60,
        )
        logger.info("Asyncpg pool created")

    return _asyncpg_pool


class DatabaseRepository:
    """
    Base repository class for database operations.

    Provides common CRUD operations.
    """

    def __init__(self, session: AsyncSession):
        self.session = session

    async def execute(self, query):
        """Execute a query and return result."""
        result = await self.session.execute(query)
        return result

    async def fetch_one(self, query):
        """Fetch single row."""
        result = await self.execute(query)
        return result.fetchone()

    async def fetch_all(self, query):
        """Fetch all rows."""
        result = await self.execute(query)
        return result.fetchall()

    async def fetch_scalar(self, query):
        """Fetch single scalar value."""
        result = await self.execute(query)
        return result.scalar()


# Create engine for null pool (useful for Celery workers)
def get_worker_engine() -> AsyncEngine:
    """
    Get engine with NullPool for Celery workers.

    Workers should not share connections, so NullPool
    creates a new connection per request.
    """
    return create_async_engine(
        settings.database.url,
        poolclass=NullPool,
        echo=settings.database.echo,
    )
