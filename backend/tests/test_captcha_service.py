import hashlib
import hmac

import pytest
from redis.exceptions import RedisError

from app.services import captcha_service


class MemoryRedis:
    def __init__(self):
        self.values = {}
        self.expiries = {}

    def set(self, key, value, *, ex, nx):
        if nx and key in self.values:
            return False
        self.values[key] = value
        self.expiries[key] = ex
        return True

    def eval(self, script, number_of_keys, key):
        assert number_of_keys == 1
        return self.values.pop(key, None)


def test_captcha_answer_is_server_side_and_challenge_is_single_use(monkeypatch):
    client = MemoryRedis()
    monkeypatch.setattr(captcha_service, "_redis_client", lambda: client)
    monkeypatch.setattr(captcha_service, "_secret", lambda: b"test-secret")
    monkeypatch.setattr(captcha_service.secrets, "choice", lambda alphabet: "A")

    captcha = captcha_service.create_captcha()
    token = captcha["captcha_token"]
    key = f"{captcha_service._CAPTCHA_KEY_PREFIX}{token}"
    expected_digest = hmac.new(
        b"test-secret", b"AAAAAA", hashlib.sha256
    ).hexdigest()

    assert token != "AAAAAA"
    assert "AAAAAA" not in token
    assert client.values[key] == expected_digest
    assert client.expiries[key] == captcha_service._CAPTCHA_TTL_SECONDS

    captcha_service.verify_captcha(token, "aaaaaa")
    with pytest.raises(ValueError, match="invalid or has expired"):
        captcha_service.verify_captcha(token, "AAAAAA")


def test_wrong_captcha_answer_consumes_the_challenge(monkeypatch):
    client = MemoryRedis()
    monkeypatch.setattr(captcha_service, "_redis_client", lambda: client)
    monkeypatch.setattr(captcha_service, "_secret", lambda: b"test-secret")
    monkeypatch.setattr(captcha_service.secrets, "choice", lambda alphabet: "B")
    captcha = captcha_service.create_captcha()

    with pytest.raises(ValueError, match="invalid or has expired"):
        captcha_service.verify_captcha(captcha["captcha_token"], "AAAAAA")
    with pytest.raises(ValueError, match="invalid or has expired"):
        captcha_service.verify_captcha(captcha["captcha_token"], "BBBBBB")


def test_captcha_store_failure_fails_closed(monkeypatch):
    class UnavailableRedis:
        def set(self, *args, **kwargs):
            raise RedisError("unavailable")

    monkeypatch.setattr(captcha_service, "_redis_client", UnavailableRedis)
    monkeypatch.setattr(captcha_service, "_secret", lambda: b"test-secret")
    monkeypatch.setattr(captcha_service.secrets, "choice", lambda alphabet: "C")

    with pytest.raises(captcha_service.CaptchaStoreUnavailable):
        captcha_service.create_captcha()
