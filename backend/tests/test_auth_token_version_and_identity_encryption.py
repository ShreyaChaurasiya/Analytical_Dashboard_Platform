from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from jose import jwt
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.api.deps import _get_authenticated_user
from app.api.routes.auth import refresh_access_token
from app.core.identity_encryption import encrypt_identity_number
from app.core.security import (
    TokenClaims,
    create_access_token,
    create_refresh_token,
    decode_access_token,
    decode_refresh_token,
    hash_password,
)
from app.models.password_reset_challenge import PasswordResetChallenge
from app.models.user import RegistrationStatus, User
from app.schemas.user import RefreshTokenRequest
from app.services.auth_service import (
    _otp_digest,
    change_password,
    complete_password_reset,
)


@pytest.fixture
def jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret")


@pytest.fixture
def identity_encryption_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "IDENTITY_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii")
    )


def _approved_user(*, token_version: int) -> User:
    return User(
        id=17,
        status=RegistrationStatus.APPROVED.value,
        token_version=token_version,
        must_reset_password=False,
    )


def test_tokens_include_token_version(jwt_secret: None) -> None:
    access_token = create_access_token(subject="17", token_version=3)
    refresh_token = create_refresh_token(subject="17", token_version=3)

    assert decode_access_token(access_token) == TokenClaims("17", 3)
    assert decode_refresh_token(refresh_token) == TokenClaims("17", 3)


def test_legacy_tokens_use_initial_token_version(jwt_secret: None) -> None:
    now = datetime.now(timezone.utc)
    legacy_refresh_token = jwt.encode(
        {
            "sub": "17",
            "iat": now,
            "exp": now + timedelta(hours=1),
            "type": "refresh",
        },
        "test-jwt-secret",
        algorithm="HS256",
    )

    assert decode_refresh_token(legacy_refresh_token) == TokenClaims("17", 1)


def test_access_token_with_old_version_is_rejected(jwt_secret: None) -> None:
    old_token = create_access_token(subject="17", token_version=1)
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer", credentials=old_token
    )
    db = Mock()
    db.get.return_value = _approved_user(token_version=2)

    with pytest.raises(HTTPException) as exc_info:
        _get_authenticated_user(credentials, db)

    assert exc_info.value.status_code == 401


def test_refresh_rejects_old_version_and_rotates_current_version(
    jwt_secret: None,
) -> None:
    db = Mock()
    db.get.return_value = _approved_user(token_version=2)

    old_request = RefreshTokenRequest(
        refresh_token=create_refresh_token(subject="17", token_version=1)
    )
    with pytest.raises(HTTPException) as exc_info:
        refresh_access_token(old_request, db)
    assert exc_info.value.status_code == 401

    current_request = RefreshTokenRequest(
        refresh_token=create_refresh_token(subject="17", token_version=2)
    )
    response = refresh_access_token(current_request, db)

    assert decode_access_token(response.access_token) == TokenClaims("17", 2)
    assert decode_refresh_token(response.refresh_token) == TokenClaims("17", 2)


def test_password_change_increments_token_version(jwt_secret: None) -> None:
    old_password = "OldPass1!"
    user = User(
        password_hash=hash_password(old_password),
        token_version=4,
        must_reset_password=True,
    )
    db = Mock()

    change_password(db, user, old_password, "NewPass2!")

    assert user.token_version == 5
    db.commit.assert_called_once()


def test_password_reset_increments_token_version(
    jwt_secret: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import auth_service

    monkeypatch.setattr(auth_service, "enforce_auth_rate_limit", lambda *args: None)
    now = datetime.now(timezone.utc)
    challenge = PasswordResetChallenge(
        id="reset-challenge",
        user_id=17,
        code_hash=_otp_digest("123456"),
        expires_at=now + timedelta(minutes=5),
        attempts=0,
    )
    user = _approved_user(token_version=6)
    db = Mock()
    db.scalar.side_effect = [17, challenge]
    db.get.return_value = user
    db.scalars.return_value = []

    complete_password_reset(
        db,
        challenge_id=challenge.id,
        code="123456",
        new_password="NewPass3!",
        client_ip="127.0.0.1",
    )

    assert user.token_version == 7
    db.commit.assert_called_once()


def test_identity_number_is_encrypted_in_database_and_decrypted_on_read(
    identity_encryption_key: None,
) -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    User.__table__.create(engine)
    identity_number = "ID-4829-1375"

    with Session(engine) as db:
        user = User(
            account_type="individual",
            full_name="Test User",
            email="test@example.com",
            phone="5551234567",
            identity_number=identity_number,
            status=RegistrationStatus.APPROVED.value,
            username="test-user",
            password_hash="test-hash",
        )
        db.add(user)
        db.commit()
        user_id = user.id

        stored_value = db.execute(
            text("SELECT identity_number FROM users WHERE id = :id"),
            {"id": user_id},
        ).scalar_one()
        db.expire(user)

        assert stored_value.startswith("fernet:v1:")
        assert identity_number not in stored_value
        assert user.identity_number == identity_number

    engine.dispose()


def test_identity_encryption_fails_closed_without_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("IDENTITY_ENCRYPTION_KEY", raising=False)

    with pytest.raises(RuntimeError, match="IDENTITY_ENCRYPTION_KEY"):
        encrypt_identity_number("ID-4829-1375")
