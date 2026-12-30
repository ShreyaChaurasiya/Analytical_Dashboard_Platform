"""Authenticated encryption for identity numbers stored in the database."""

import os

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.engine import Dialect
from sqlalchemy.types import Text, TypeDecorator


_CIPHERTEXT_PREFIX = "fernet:v1:"


class IdentityEncryptionError(RuntimeError):
    """Raised when identity data cannot be safely encrypted or decrypted."""


def _cipher() -> Fernet:
    key = os.getenv("IDENTITY_ENCRYPTION_KEY")
    if not key:
        raise IdentityEncryptionError("IDENTITY_ENCRYPTION_KEY is not configured")
    try:
        return Fernet(key.encode("ascii"))
    except (UnicodeEncodeError, ValueError) as exc:
        raise IdentityEncryptionError(
            "IDENTITY_ENCRYPTION_KEY must be a valid Fernet key"
        ) from exc


def encrypt_identity_number(value: str) -> str:
    encrypted = _cipher().encrypt(value.encode("utf-8")).decode("ascii")
    return _CIPHERTEXT_PREFIX + encrypted


def decrypt_identity_number(value: str) -> str:
    if not value.startswith(_CIPHERTEXT_PREFIX):
        raise IdentityEncryptionError("Stored identity number is not encrypted")
    try:
        token = value[len(_CIPHERTEXT_PREFIX) :].encode("ascii")
        return _cipher().decrypt(token).decode("utf-8")
    except (InvalidToken, UnicodeDecodeError, UnicodeEncodeError) as exc:
        raise IdentityEncryptionError(
            "Stored identity number could not be decrypted with the configured key"
        ) from exc


class EncryptedIdentityNumber(TypeDecorator[str]):
    impl = Text
    cache_ok = True

    def process_bind_param(self, value: str | None, _dialect: Dialect) -> str | None:
        if value is None:
            return None
        return encrypt_identity_number(value)

    def process_result_value(self, value: str | None, _dialect: Dialect) -> str | None:
        if value is None:
            return None
        return decrypt_identity_number(value)
