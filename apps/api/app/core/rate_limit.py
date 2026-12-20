from typing import Any

import redis as redis_lib
from fastapi import Depends, HTTPException, status

from app.core.config import get_settings
from app.core.tenant import TenantContext, get_tenant_context

_redis_client: Any = None


def get_redis_client() -> Any:
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        _redis_client = redis_lib.Redis.from_url(settings.REDIS_URL)
    return _redis_client


def set_redis_client(client: Any) -> None:
    """Override Redis client (e.g. with FakeRedis in tests)."""
    global _redis_client
    _redis_client = client


def allow(redis_client: Any, key: str, limit: int, window: int = 60) -> bool:
    """Fixed-window Redis counter limiter."""
    count = int(redis_client.incr(key))
    if count == 1:
        redis_client.expire(key, window)
    return count <= limit


async def enforce_ai_rate_limit(
    ctx: TenantContext = Depends(get_tenant_context),
) -> None:
    """Per-tenant Redis rate limiter for AI endpoints."""
    settings = get_settings()
    client = get_redis_client()
    key = f"ai_rl:{ctx.tenant_id}"
    if not allow(client, key, limit=settings.AI_RATE_LIMIT_PER_MINUTE, window=60):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="AI endpoint rate limit exceeded. Please wait before retrying.",
        )
