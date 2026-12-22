"""Async Redis and Redis Streams connection management."""

from typing import Any
import redis.asyncio as aioredis

from shared.config import get_settings

_redis_client: aioredis.Redis | None = None


def get_redis_client() -> aioredis.Redis:
    """Return or initialize the async Redis client."""
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        _redis_client = aioredis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
    return _redis_client


async def ensure_stream_group(stream_key: str, group_name: str) -> None:
    """Create a Redis Stream consumer group if it does not already exist."""
    client = get_redis_client()
    try:
        await client.xgroup_create(
            name=stream_key,
            groupname=group_name,
            id="0",
            mkstream=True,
        )
    except aioredis.ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def publish_stream_event(stream_key: str, payload: dict[str, Any]) -> str:
    """Publish an event to a Redis Stream and return the message ID."""
    client = get_redis_client()
    serialized = {k: str(v) for k, v in payload.items()}
    return await client.xadd(stream_key, serialized)


async def check_redis_health() -> tuple[bool, str | None]:
    """Check Redis connectivity via PING."""
    try:
        client = get_redis_client()
        pong = await client.ping()
        return bool(pong), None
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


async def close_redis() -> None:
    """Close the Redis client on shutdown."""
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None
