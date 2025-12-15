"""
Redis client for caching and message queue support.
"""

import json
from typing import Any

import redis.asyncio as redis
import structlog

from src.core.config import settings

logger = structlog.get_logger(__name__)

# Global Redis client
_redis_client: redis.Redis | None = None


async def get_redis() -> redis.Redis:
    """Get or create Redis client."""
    global _redis_client

    if _redis_client is None:
        _redis_client = redis.from_url(
            settings.redis.url,
            encoding="utf-8",
            decode_responses=True,
        )
        # Test connection
        await _redis_client.ping()
        logger.info("Redis connection established")

    return _redis_client


async def close_redis() -> None:
    """Close Redis connection."""
    global _redis_client

    if _redis_client is not None:
        await _redis_client.close()
        _redis_client = None
        logger.info("Redis connection closed")


class RedisCache:
    """
    High-level caching interface for Redis.

    Provides JSON serialization and TTL management.
    """

    def __init__(self, prefix: str = "lidar:", default_ttl: int | None = None):
        self.prefix = prefix
        self.default_ttl = default_ttl or settings.redis.cache_ttl
        self._client: redis.Redis | None = None

    async def _get_client(self) -> redis.Redis:
        """Get Redis client."""
        if self._client is None:
            self._client = await get_redis()
        return self._client

    def _make_key(self, key: str) -> str:
        """Create prefixed key."""
        return f"{self.prefix}{key}"

    async def get(self, key: str) -> Any | None:
        """
        Get value from cache.

        Args:
            key: Cache key

        Returns:
            Cached value or None if not found
        """
        client = await self._get_client()
        value = await client.get(self._make_key(key))

        if value is None:
            return None

        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value

    async def set(
        self,
        key: str,
        value: Any,
        ttl: int | None = None,
    ) -> bool:
        """
        Set value in cache.

        Args:
            key: Cache key
            value: Value to cache (will be JSON serialized)
            ttl: Time to live in seconds (None for default)

        Returns:
            True if set successfully
        """
        client = await self._get_client()
        ttl = ttl if ttl is not None else self.default_ttl

        try:
            serialized = json.dumps(value)
        except (TypeError, ValueError):
            serialized = str(value)

        if ttl:
            await client.setex(self._make_key(key), ttl, serialized)
        else:
            await client.set(self._make_key(key), serialized)

        return True

    async def delete(self, key: str) -> bool:
        """Delete key from cache."""
        client = await self._get_client()
        result = await client.delete(self._make_key(key))
        return result > 0

    async def exists(self, key: str) -> bool:
        """Check if key exists."""
        client = await self._get_client()
        return await client.exists(self._make_key(key)) > 0

    async def get_or_set(
        self,
        key: str,
        factory: callable,
        ttl: int | None = None,
    ) -> Any:
        """
        Get from cache or compute and set.

        Args:
            key: Cache key
            factory: Async function to compute value if not cached
            ttl: Time to live

        Returns:
            Cached or computed value
        """
        value = await self.get(key)

        if value is not None:
            return value

        # Compute new value
        value = await factory()
        await self.set(key, value, ttl)

        return value

    async def clear_pattern(self, pattern: str) -> int:
        """
        Delete all keys matching pattern.

        Args:
            pattern: Key pattern with wildcards (*)

        Returns:
            Number of keys deleted
        """
        client = await self._get_client()
        full_pattern = self._make_key(pattern)

        keys = []
        async for key in client.scan_iter(match=full_pattern):
            keys.append(key)

        if keys:
            return await client.delete(*keys)

        return 0

    async def incr(self, key: str, amount: int = 1) -> int:
        """Increment a counter."""
        client = await self._get_client()
        return await client.incrby(self._make_key(key), amount)

    async def decr(self, key: str, amount: int = 1) -> int:
        """Decrement a counter."""
        client = await self._get_client()
        return await client.decrby(self._make_key(key), amount)


class RateLimiter:
    """
    Redis-based rate limiter for crawling.

    Implements token bucket algorithm.
    """

    def __init__(
        self,
        prefix: str = "ratelimit:",
        default_rate: float = 1.0,  # Requests per second
        default_burst: int = 10,     # Max burst size
    ):
        self.prefix = prefix
        self.default_rate = default_rate
        self.default_burst = default_burst
        self._client: redis.Redis | None = None

    async def _get_client(self) -> redis.Redis:
        """Get Redis client."""
        if self._client is None:
            self._client = await get_redis()
        return self._client

    def _make_key(self, domain: str) -> str:
        """Create rate limit key for domain."""
        return f"{self.prefix}{domain}"

    async def acquire(
        self,
        domain: str,
        rate: float | None = None,
        burst: int | None = None,
    ) -> tuple[bool, float]:
        """
        Try to acquire a rate limit token.

        Args:
            domain: Domain to rate limit
            rate: Requests per second
            burst: Max burst size

        Returns:
            Tuple of (allowed, wait_time)
            - allowed: True if request is allowed
            - wait_time: Seconds to wait if not allowed
        """
        rate = rate or self.default_rate
        burst = burst or self.default_burst

        client = await self._get_client()
        key = self._make_key(domain)

        # Lua script for atomic token bucket
        script = """
        local key = KEYS[1]
        local rate = tonumber(ARGV[1])
        local burst = tonumber(ARGV[2])
        local now = tonumber(ARGV[3])

        local bucket = redis.call('HMGET', key, 'tokens', 'last_update')
        local tokens = tonumber(bucket[1]) or burst
        local last_update = tonumber(bucket[2]) or now

        -- Add tokens based on time elapsed
        local elapsed = now - last_update
        tokens = math.min(burst, tokens + (elapsed * rate))

        if tokens >= 1 then
            -- Allow request, remove a token
            tokens = tokens - 1
            redis.call('HMSET', key, 'tokens', tokens, 'last_update', now)
            redis.call('EXPIRE', key, 3600)  -- Expire after 1 hour of inactivity
            return {1, 0}
        else
            -- Deny request, return wait time
            local wait_time = (1 - tokens) / rate
            return {0, wait_time}
        end
        """

        import time

        now = time.time()
        result = await client.eval(script, 1, key, rate, burst, now)

        allowed = bool(result[0])
        wait_time = float(result[1])

        if not allowed:
            logger.debug(
                "Rate limited",
                domain=domain,
                wait_time=wait_time,
            )

        return allowed, wait_time

    async def wait_and_acquire(
        self,
        domain: str,
        rate: float | None = None,
        burst: int | None = None,
        max_wait: float = 30.0,
    ) -> bool:
        """
        Wait for rate limit and acquire token.

        Args:
            domain: Domain to rate limit
            rate: Requests per second
            burst: Max burst size
            max_wait: Maximum time to wait in seconds

        Returns:
            True if acquired within max_wait, False otherwise
        """
        import asyncio

        total_waited = 0.0

        while total_waited < max_wait:
            allowed, wait_time = await self.acquire(domain, rate, burst)

            if allowed:
                return True

            if total_waited + wait_time > max_wait:
                return False

            await asyncio.sleep(wait_time)
            total_waited += wait_time

        return False

    async def get_status(self, domain: str) -> dict:
        """Get current rate limit status for domain."""
        client = await self._get_client()
        key = self._make_key(domain)

        bucket = await client.hgetall(key)

        return {
            "domain": domain,
            "tokens": float(bucket.get("tokens", self.default_burst)),
            "last_update": float(bucket.get("last_update", 0)),
        }


# =============================================================================
# Factory Functions
# =============================================================================


def get_cache(prefix: str = "cache:") -> RedisCache:
    """Get cache instance with prefix."""
    return RedisCache(prefix=f"lidar:{prefix}")


def get_rate_limiter() -> RateLimiter:
    """Get rate limiter instance."""
    return RateLimiter(prefix="lidar:ratelimit:")


# Specialized caches
embedding_cache = RedisCache(prefix="lidar:embedding:", default_ttl=86400)  # 24 hours
search_cache = RedisCache(prefix="lidar:search:", default_ttl=300)  # 5 minutes
document_cache = RedisCache(prefix="lidar:doc:", default_ttl=3600)  # 1 hour
