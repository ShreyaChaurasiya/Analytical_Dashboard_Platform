"""Small, stateless CAPTCHA challenges for public authentication endpoints."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time


_CAPTCHA_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CAPTCHA_TTL_SECONDS = 600


def _secret() -> bytes:
    value = os.getenv("JWT_SECRET_KEY", "").strip()
    if not value:
        raise RuntimeError("JWT_SECRET_KEY is not configured")
    return value.encode("utf-8")


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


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
        '<rect width="205" height="62" rx="8" fill="#eef5f0" />'
        '<g stroke="#9bb7a5" stroke-width="1.5" opacity=".75">'
        f'{lines}</g><g fill="#173d2a">{letters}</g></svg>'
    )
    image_data = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{image_data}"


def create_captcha() -> dict[str, str | int]:
    code = "".join(secrets.choice(_CAPTCHA_ALPHABET) for _ in range(6))
    payload = {"code": code, "expires_at": int(time.time()) + _CAPTCHA_TTL_SECONDS}
    encoded_payload = _encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = _encode(hmac.new(_secret(), encoded_payload.encode("ascii"), hashlib.sha256).digest())
    return {
        "captcha_token": f"{encoded_payload}.{signature}",
        "image": _captcha_image(code),
        "expires_in": _CAPTCHA_TTL_SECONDS,
    }


def verify_captcha(token: str, answer: str) -> None:
    try:
        encoded_payload, encoded_signature = token.split(".", 1)
        expected_signature = hmac.new(
            _secret(), encoded_payload.encode("ascii"), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(_decode(encoded_signature), expected_signature):
            raise ValueError
        payload = json.loads(_decode(encoded_payload))
        if int(payload["expires_at"]) < int(time.time()):
            raise ValueError
        if not hmac.compare_digest(str(payload["code"]), answer.strip().upper()):
            raise ValueError
    except (ValueError, KeyError, TypeError, json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("The CAPTCHA code is invalid or has expired.") from None
