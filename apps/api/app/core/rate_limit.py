import time
from collections import defaultdict, deque
from typing import Deque, Dict

from fastapi import Depends, HTTPException, status

from app.core.config import get_settings
from app.core.tenant import TenantContext, get_tenant_context

_memory_buckets: Dict[str, Deque[float]] = defaultdict(deque)


async def enforce_ai_rate_limit(
    ctx: TenantContext = Depends(get_tenant_context),
) -> None:
    """Per-tenant sliding window rate limiter for AI endpoints."""
    settings = get_settings()
    limit = settings.AI_RATE_LIMIT_PER_MINUTE
    window = 60.0
    now = time.monotonic()
    key = f"ai_rl:{ctx.tenant_id}"

    bucket = _memory_buckets[key]
    while bucket and (now - bucket[0]) > window:
        bucket.popleft()

    if len(bucket) >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="AI endpoint rate limit exceeded. Please wait before retrying.",
        )
    bucket.append(now)
