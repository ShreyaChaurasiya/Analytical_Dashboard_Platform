"""Redis-backed fixed-window limits for authentication endpoints."""

import hashlib
import logging
from collections.abc import Callable

import redis
from fastapi import HTTPException, Request, status

from app.core.config import settings

logger = logging.getLogger(__name__)
_client = redis.Redis.from_url(settings.redis_url, decode_responses=True)
_INCREMENT_WINDOW = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""


def rate_limit(bucket: str, maximum: int, window_seconds: int) -> Callable:
    """Return a request dependency keyed by endpoint bucket and direct peer IP."""
    def enforce(request: Request) -> None:
        address = request.client.host if request.client else "unknown"
        address_hash = hashlib.sha256(address.encode("utf-8")).hexdigest()[:24]
        key = f"adp:rate:{bucket}:{address_hash}"
        try:
            count = int(_client.eval(_INCREMENT_WINDOW, 1, key, window_seconds))
        except redis.RedisError as error:
            logger.error("Authentication rate-limit storage unavailable", extra={"bucket": bucket})
            if settings.rate_limit_fail_closed:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Authentication is temporarily unavailable. Try again shortly.",
                ) from error
            return
        if count > maximum:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many attempts. Wait a little and try again.",
                headers={"Retry-After": str(window_seconds)},
            )

    return enforce
