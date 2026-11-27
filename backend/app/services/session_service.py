"""Create, rotate, and revoke opaque browser refresh sessions."""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.refresh_session import RefreshSession
from app.models.user import RegistrationStatus, User


class RefreshTokenReuseError(ValueError):
    """A refresh credential was reused after it had already been rotated."""


def _token_hash(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_refresh_session(
    db: Session,
    user_id: int,
    *,
    family_id: str | None = None,
) -> str:
    raw_token = secrets.token_urlsafe(48)
    db.add(
        RefreshSession(
            user_id=user_id,
            family_id=family_id or str(uuid4()),
            token_hash=_token_hash(raw_token),
            expires_at=datetime.now(timezone.utc)
            + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    return raw_token


def rotate_refresh_session(db: Session, raw_token: str) -> tuple[User, str] | None:
    session = db.scalar(
        select(RefreshSession)
        .where(RefreshSession.token_hash == _token_hash(raw_token))
        .with_for_update()
    )
    if session is None:
        return None

    now = datetime.now(timezone.utc)
    expires_at = session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if session.consumed_at is not None:
        db.execute(
            update(RefreshSession)
            .where(RefreshSession.family_id == session.family_id)
            .values(revoked_at=now)
        )
        db.commit()
        raise RefreshTokenReuseError("This session has expired. Sign in again.")
    if session.revoked_at is not None or expires_at <= now:
        return None

    user = db.get(User, session.user_id)
    if user is None or user.status != RegistrationStatus.APPROVED.value:
        session.revoked_at = now
        db.commit()
        return None

    session.consumed_at = now
    next_token = create_refresh_session(db, user.id, family_id=session.family_id)
    db.commit()
    return user, next_token


def revoke_refresh_session(db: Session, raw_token: str | None) -> None:
    if not raw_token:
        return
    session = db.scalar(
        select(RefreshSession).where(
            RefreshSession.token_hash == _token_hash(raw_token)
        )
    )
    if session is None:
        return
    now = datetime.now(timezone.utc)
    db.execute(
        update(RefreshSession)
        .where(RefreshSession.family_id == session.family_id)
        .values(revoked_at=now)
    )


def revoke_user_refresh_sessions(db: Session, user_id: int) -> None:
    db.execute(
        update(RefreshSession)
        .where(
            RefreshSession.user_id == user_id,
            RefreshSession.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(timezone.utc))
    )
