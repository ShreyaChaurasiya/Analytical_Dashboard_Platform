import pytest
from redis.exceptions import RedisError

from app.services import auth_rate_limit_service as service


class MemoryRedis:
    def __init__(self):
        self.counts = {}

    def eval(self, script, number_of_keys, account_key, ip_key, window_seconds):
        assert number_of_keys == 2
        account_count = self.counts.get(account_key, 0) + 1
        ip_count = self.counts.get(ip_key, 0) + 1
        self.counts[account_key] = account_count
        self.counts[ip_key] = ip_count
        return [account_count, window_seconds, ip_count, window_seconds]


@pytest.fixture(autouse=True)
def configured_secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")


def test_rate_limit_follows_account_across_ips(monkeypatch):
    client = MemoryRedis()
    monkeypatch.setattr(service, "_redis_client", lambda: client)
    monkeypatch.setitem(
        service._RATE_LIMITS,
        "login",
        service.RateLimitPolicy(account_limit=2, ip_limit=10, window_seconds=60),
    )

    service.enforce_auth_rate_limit("login", "user:42", "192.0.2.1")
    service.enforce_auth_rate_limit("login", "user:42", "192.0.2.2")

    with pytest.raises(service.AuthRateLimitExceeded) as error:
        service.enforce_auth_rate_limit("login", "user:42", "192.0.2.3")
    assert error.value.retry_after == 60


def test_rate_limit_follows_ip_across_accounts(monkeypatch):
    client = MemoryRedis()
    monkeypatch.setattr(service, "_redis_client", lambda: client)
    monkeypatch.setitem(
        service._RATE_LIMITS,
        "login",
        service.RateLimitPolicy(account_limit=10, ip_limit=2, window_seconds=60),
    )

    service.enforce_auth_rate_limit("login", "user:1", "192.0.2.5")
    service.enforce_auth_rate_limit("login", "user:2", "192.0.2.5")

    with pytest.raises(service.AuthRateLimitExceeded):
        service.enforce_auth_rate_limit("login", "user:3", "192.0.2.5")


def test_rate_limit_fails_closed_when_redis_is_unavailable(monkeypatch):
    class UnavailableRedis:
        def eval(self, *args):
            raise RedisError("unavailable")

    monkeypatch.setattr(service, "_redis_client", UnavailableRedis)

    with pytest.raises(service.AuthRateLimitUnavailable):
        service.enforce_auth_rate_limit("login", "user:42", "192.0.2.1")
