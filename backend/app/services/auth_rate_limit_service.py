"""Shared Redis-backed rate limits for authentication flows."""

import hashlib
import hmac
import os
from dataclasses import dataclass
from functools import lru_cache

from redis import Redis
from redis.exceptions import RedisError

from app.core.config import settings


@dataclass(frozen=True)
class RateLimitPolicy:
    account_limit: int
    ip_limit: int
    window_seconds: int


_RATE_LIMITS = {
    "login": RateLimitPolicy(account_limit=10, ip_limit=40, window_seconds=900),
    "password_reset": RateLimitPolicy(
        account_limit=3, ip_limit=20, window_seconds=3600
    ),
    "login_code": RateLimitPolicy(account_limit=10, ip_limit=40, window_seconds=900),
    "password_reset_code": RateLimitPolicy(
        account_limit=10, ip_limit=40, window_seconds=900
    ),
}
_RATE_LIMIT_KEY_PREFIX = "adp:auth:rate:"
_INCREMENT_SCRIPT = """
local account_count = redis.call("INCR", KEYS[1])
if account_count == 1 then
    redis.call("EXPIRE", KEYS[1], ARGV[1])
end
local account_ttl = redis.call("TTL", KEYS[1])
local ip_count = redis.call("INCR", KEYS[2])
if ip_count == 1 then
    redis.call("EXPIRE", KEYS[2], ARGV[1])
end
local ip_ttl = redis.call("TTL", KEYS[2])
return {account_count, account_ttl, ip_count, ip_ttl}
"""


class AuthRateLimitExceeded(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = max(1, retry_after)
        super().__init__("Too many authentication attempts. Try again later.")


class AuthRateLimitUnavailable(RuntimeError):
    """Raised when authentication limits cannot be enforced safely."""


@lru_cache(maxsize=1)
def _redis_client() -> Redis:
    return Redis.from_url(settings.redis_url, decode_responses=True)


def _key_digest(value: str) -> str:
    secret = os.getenv("JWT_SECRET_KEY", "").strip()
    if not secret:
        raise AuthRateLimitUnavailable(
            "Authentication is temporarily unavailable."
        )
    return hmac.new(
        secret.encode("utf-8"),
        value.strip().casefold().encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def enforce_auth_rate_limit(action: str, account_key: str, client_ip: str) -> None:
    policy = _RATE_LIMITS.get(action)
    if policy is None:
        raise ValueError(f"Unknown authentication rate-limit action: {action}")

    account_digest = _key_digest(account_key)
    ip_digest = _key_digest(client_ip or "unknown")
    keys = (
        f"{_RATE_LIMIT_KEY_PREFIX}{action}:account:{account_digest}",
        f"{_RATE_LIMIT_KEY_PREFIX}{action}:ip:{ip_digest}",
    )
    try:
        counts = _redis_client().eval(
            _INCREMENT_SCRIPT, 2, *keys, policy.window_seconds
        )
    except RedisError as error:
        raise AuthRateLimitUnavailable(
            "Authentication is temporarily unavailable."
        ) from error

    if not isinstance(counts, (list, tuple)) or len(counts) != 4:
        raise AuthRateLimitUnavailable(
            "Authentication is temporarily unavailable."
        )

    account_count, account_ttl, ip_count, ip_ttl = map(int, counts)
    retry_after = 0
    if account_count > policy.account_limit:
        retry_after = max(retry_after, account_ttl)
    if ip_count > policy.ip_limit:
        retry_after = max(retry_after, ip_ttl)
    if retry_after:
        raise AuthRateLimitExceeded(retry_after)
