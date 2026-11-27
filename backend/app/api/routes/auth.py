from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_user_for_password_change
from app.api.rate_limit import rate_limit
from app.core.security import create_access_token
from app.core.config import settings
from app.services.audit_service import record_audit_event
from app.models.user import User
from app.schemas.user import (
    LoginOtpResendRequest,
    LoginOtpResendResponse,
    LoginOtpVerifyRequest,
    LoginOtpVerifyResponse,
    LoginRequest,
    LoginResponse,
    PasswordChangeRequest,
    PasswordChangeResponse,
    PasswordResetCompleteRequest,
    PasswordResetCompleteResponse,
    PasswordResetRequest,
    PasswordResetStartResponse,
    RegistrationCreate,
    RegistrationResponse,
)
from app.services.auth_service import (
    authenticate_user,
    change_password,
    complete_password_reset,
    register_user,
    resend_login_code,
    start_password_reset,
    start_login_challenge,
    verify_login_code,
)
from app.services.email_service import EmailDeliveryError
from app.services.session_service import (
    RefreshTokenReuseError,
    create_refresh_session,
    revoke_refresh_session,
    rotate_refresh_session,
)

router = APIRouter()


@router.post(
    "/register",
    response_model=RegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("register", 5, 3600))],
)
def register(payload: RegistrationCreate, db: Session = Depends(get_db)) -> RegistrationResponse:
    try:
        return register_user(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except EmailDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with these details already exists.",
        ) from exc


@router.post(
    "/login",
    response_model=LoginResponse,
    dependencies=[Depends(rate_limit("login", 10, 60))],
)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> LoginResponse:
    try:
        user = authenticate_user(
            db,
            username_or_email=payload.username,
            password=payload.password,
        )
    except ValueError as exc:
        record_audit_event(
            db,
            action="auth.login",
            resource_type="user_session",
            outcome="failure",
            ip=request.client.host if request.client else None,
            details={"stage": "password"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    try:
        challenge_id, masked_email = start_login_challenge(db, user)
    except EmailDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return LoginResponse(
        challenge_id=challenge_id,
        email=masked_email,
        message="A sign-in verification code was sent to your email.",
    )


@router.post(
    "/login/verify-otp",
    response_model=LoginOtpVerifyResponse,
    dependencies=[Depends(rate_limit("login_otp", 8, 600))],
)
def verify_login_otp(
    payload: LoginOtpVerifyRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> LoginOtpVerifyResponse:
    try:
        user = verify_login_code(db, payload.challenge_id, payload.code)
    except ValueError as exc:
        record_audit_event(
            db,
            action="auth.login",
            resource_type="user_session",
            outcome="failure",
            ip=request.client.host if request.client else None,
            details={"stage": "otp"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    token = create_access_token(subject=str(user.id))
    refresh_token = create_refresh_session(db, user.id)
    record_audit_event(
        db,
        action="auth.login",
        resource_type="user",
        actor_user_id=user.id,
        resource_id=user.id,
        ip=request.client.host if request.client else None,
        details={"method": "email_otp"},
    )
    db.commit()
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=refresh_token,
        max_age=int(timedelta(days=settings.refresh_token_expire_days).total_seconds()),
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite=settings.refresh_cookie_samesite,
        path="/api/auth",
    )
    return LoginOtpVerifyResponse(
        access_token=token,
        username=user.username or user.email,
        password_reset_required=user.must_reset_password,
        message=(
            "Login successful. Reset your temporary password."
            if user.must_reset_password
            else "Login successful."
        ),
    )


@router.post(
    "/login/resend-otp",
    response_model=LoginOtpResendResponse,
    dependencies=[Depends(rate_limit("login_otp_resend", 5, 3600))],
)
def resend_login_otp(
    payload: LoginOtpResendRequest,
    db: Session = Depends(get_db),
) -> LoginOtpResendResponse:
    try:
        resend_login_code(db, payload.challenge_id)
    except EmailDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc

    return LoginOtpResendResponse(message="A new sign-in code was sent to your email.")


@router.post(
    "/password/forgot",
    response_model=PasswordResetStartResponse,
    dependencies=[Depends(rate_limit("password_forgot", 5, 3600))],
)
def forgot_password(
    payload: PasswordResetRequest,
    db: Session = Depends(get_db),
) -> PasswordResetStartResponse:
    try:
        challenge_id = start_password_reset(db, str(payload.email))
    except EmailDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return PasswordResetStartResponse(
        challenge_id=challenge_id,
        message="If an active account uses that email, a password reset code has been sent.",
    )


@router.post(
    "/password/reset",
    response_model=PasswordResetCompleteResponse,
    dependencies=[Depends(rate_limit("password_reset", 10, 600))],
)
def reset_password(
    payload: PasswordResetCompleteRequest,
    db: Session = Depends(get_db),
) -> PasswordResetCompleteResponse:
    try:
        complete_password_reset(
            db,
            challenge_id=payload.challenge_id,
            code=payload.code,
            new_password=payload.new_password,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return PasswordResetCompleteResponse(message="Password reset successfully.")


@router.post(
    "/refresh",
    response_model=LoginOtpVerifyResponse,
    dependencies=[Depends(rate_limit("refresh", 30, 60))],
)
def refresh_session(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> LoginOtpVerifyResponse:
    raw_token = request.cookies.get(settings.refresh_cookie_name)
    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in again to continue.")
    try:
        rotated = rotate_refresh_session(db, raw_token)
    except RefreshTokenReuseError as exc:
        response.delete_cookie(
            settings.refresh_cookie_name,
            path="/api/auth",
            secure=settings.refresh_cookie_secure,
            httponly=True,
            samesite=settings.refresh_cookie_samesite,
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    if rotated is None:
        response.delete_cookie(
            settings.refresh_cookie_name,
            path="/api/auth",
            secure=settings.refresh_cookie_secure,
            httponly=True,
            samesite=settings.refresh_cookie_samesite,
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in again to continue.")

    user, next_refresh_token = rotated
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=next_refresh_token,
        max_age=int(timedelta(days=settings.refresh_token_expire_days).total_seconds()),
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite=settings.refresh_cookie_samesite,
        path="/api/auth",
    )
    return LoginOtpVerifyResponse(
        access_token=create_access_token(subject=str(user.id)),
        username=user.username or user.email,
        password_reset_required=user.must_reset_password,
        message="Session refreshed.",
    )


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    revoke_refresh_session(db, request.cookies.get(settings.refresh_cookie_name))
    db.commit()
    response.delete_cookie(
        settings.refresh_cookie_name,
        path="/api/auth",
        secure=settings.refresh_cookie_secure,
        httponly=True,
        samesite=settings.refresh_cookie_samesite,
    )
    return {"message": "Signed out."}


@router.post("/change-password", response_model=PasswordChangeResponse)
def change_user_password(
    payload: PasswordChangeRequest,
    user: User = Depends(get_user_for_password_change),
    db: Session = Depends(get_db),
) -> PasswordChangeResponse:
    try:
        change_password(
            db,
            user=user,
            current_password=payload.current_password,
            new_password=payload.new_password,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return PasswordChangeResponse(message="Password changed successfully.")
