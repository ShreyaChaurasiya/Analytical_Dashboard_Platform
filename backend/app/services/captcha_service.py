"""Short-lived, single-use CAPTCHA challenges backed by Redis."""

import base64
import hashlib
import hmac
import os
import re
import secrets
from functools import lru_cache

from redis import Redis
from redis.exceptions import RedisError

from app.core.config import settings


_CAPTCHA_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CAPTCHA_TTL_SECONDS = 600
_CAPTCHA_KEY_PREFIX = "adp:captcha:"
_CAPTCHA_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}$")
_CONSUME_SCRIPT = """
local value = redis.call("GET", KEYS[1])
if value then
    redis.call("DEL", KEYS[1])
end
return value
"""


class CaptchaStoreUnavailable(RuntimeError):
    """Raised when CAPTCHA state cannot be safely read from or written to Redis."""


def _secret() -> bytes:
    value = os.getenv("JWT_SECRET_KEY", "").strip()
    if not value:
        raise RuntimeError("JWT_SECRET_KEY is not configured")
    return value.encode("utf-8")


@lru_cache(maxsize=1)
def _redis_client() -> Redis:
    return Redis.from_url(settings.redis_url, decode_responses=True)


def _answer_digest(answer: str) -> str:
    return hmac.new(
        _secret(), answer.strip().upper().encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _captcha_image(code: str) -> str:
    """Return a self-contained SVG image; the answer is not sent as plain text."""
    positions = [25, 55, 85, 115, 145, 175]
    letters = "".join(
        f'<text x="{x}" y="42" transform="rotate({secrets.randbelow(21) - 10} {x} 32)" '
        f'font-size="28" font-family="monospace" font-weight="700">{char}</text>'
        for x, char in zip(positions, code)
    )
    lines = "".join(
        f'<path d="M{secrets.randbelow(190)} {secrets.randbelow(55)} '
        f'L{secrets.randbelow(190)} {secrets.randbelow(55)}" />'
        for _ in range(4)
    )
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="205" height="62" viewBox="0 0 205 62">'
        '<rect width="205" height="62" rx="8" fill="#ffffff" />'
        '<g stroke="#9bb7a5" stroke-width="1.5" opacity=".75">'
        f'{lines}</g><g fill="#173d2a">{letters}</g></svg>'
    )
    image_data = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{image_data}"


def create_captcha() -> dict[str, str | int]:
    code = "".join(secrets.choice(_CAPTCHA_ALPHABET) for _ in range(6))
    client = _redis_client()
    for _ in range(3):
        token = secrets.token_urlsafe(32)
        try:
            created = client.set(
                f"{_CAPTCHA_KEY_PREFIX}{token}",
                _answer_digest(code),
                ex=_CAPTCHA_TTL_SECONDS,
                nx=True,
            )
        except RedisError as error:
            raise CaptchaStoreUnavailable(
                "CAPTCHA verification is temporarily unavailable."
            ) from error
        if created:
            return {
                "captcha_token": token,
                "image": _captcha_image(code),
                "expires_in": _CAPTCHA_TTL_SECONDS,
            }
    raise CaptchaStoreUnavailable("Could not create a CAPTCHA challenge.")


def verify_captcha(token: str, answer: str) -> None:
    if not _CAPTCHA_TOKEN_PATTERN.fullmatch(token):
        raise ValueError("The CAPTCHA code is invalid or has expired.")

    try:
        stored_digest = _redis_client().eval(
            _CONSUME_SCRIPT, 1, f"{_CAPTCHA_KEY_PREFIX}{token}"
        )
    except RedisError as error:
        raise CaptchaStoreUnavailable(
            "CAPTCHA verification is temporarily unavailable."
        ) from error

    if not stored_digest or not hmac.compare_digest(
        stored_digest, _answer_digest(answer)
    ):
        raise ValueError("The CAPTCHA code is invalid or has expired.")
