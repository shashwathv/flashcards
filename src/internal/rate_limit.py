import logging
import os
import time
from collections import defaultdict
from typing import Dict, List

from fastapi import HTTPException, Request

logger = logging.getLogger(__name__)

_redis = None
try:
    import redis

    _redis = redis.Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)
    _redis.ping()
except Exception as e:
    logger.warning("Rate limiter falling back to in-memory store (no Redis): %s", e)
    _redis = None

# In-memory fallback only: per-process, so it's approximate under multiple
# workers. Good enough as a cost/abuse backstop when Redis isn't configured.
_mem_hits: Dict[str, List[float]] = defaultdict(list)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limiter(bucket: str, max_requests: int, window_seconds: int):
    """FastAPI dependency: caps requests per client IP within a rolling window."""

    def dependency(request: Request) -> None:
        key = f"kanzen:ratelimit:{bucket}:{_client_ip(request)}"

        if _redis is not None:
            count = _redis.incr(key)
            if count == 1:
                _redis.expire(key, window_seconds)
            if count > max_requests:
                raise HTTPException(429, "Too many requests. Please slow down and try again later.")
            return

        now = time.time()
        hits = [t for t in _mem_hits[key] if now - t < window_seconds]
        if len(hits) >= max_requests:
            _mem_hits[key] = hits
            raise HTTPException(429, "Too many requests. Please slow down and try again later.")
        hits.append(now)
        _mem_hits[key] = hits

    return dependency
