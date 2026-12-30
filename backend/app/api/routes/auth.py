from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_user_for_password_change
from app.core.identity_encryption import IdentityEncryptionError
from app.core.security import create_access_token, create_refresh_token, decode_refresh_token
from app.models.user import RegistrationStatus, User
from app.schemas.user import (
    LoginOtpResendRequest,
    LoginOtpResendResponse,
    LoginOtpVerifyRequest,
    LoginOtpVerifyResponse,
    LoginRequest,
    LoginResponse,
    CaptchaResponse,
    PasswordChangeRequest,
    PasswordChangeResponse,
    PasswordResetCompleteRequest,
    PasswordResetCompleteResponse,
    PasswordResetRequest,
    PasswordResetStartResponse,
    RegistrationCreate,
    RegistrationResponse,
    RefreshTokenRequest,
    RefreshTokenResponse,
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
from app.services.auth_rate_limit_service import (
    AuthRateLimitExceeded,
    AuthRateLimitUnavailable,
)
from app.services.captcha_service import (
    CaptchaStoreUnavailable,
    create_captcha,
    verify_captcha,
)

router = APIRouter()


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _rate_limit_http_error(
    error: AuthRateLimitExceeded | AuthRateLimitUnavailable,
) -> HTTPException:
    if isinstance(error, AuthRateLimitExceeded):
        return HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(error),
            headers={"Retry-After": str(error.retry_after)},
        )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Authentication is temporarily unavailable.",
    )


@router.get("/captcha", response_model=CaptchaResponse)
def captcha() -> CaptchaResponse:
    try:
        return CaptchaResponse(**create_captcha())
    except CaptchaStoreUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="CAPTCHA verification is temporarily unavailable.",
        ) from exc


def _verify_captcha_or_raise(token: str, answer: str) -> None:
    try:
        verify_captcha(token, answer)
    except CaptchaStoreUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="CAPTCHA verification is temporarily unavailable.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.post(
    "/register",
    response_model=RegistrationResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(payload: RegistrationCreate, db: Session = Depends(get_db)) -> RegistrationResponse:
    _verify_captcha_or_raise(payload.captcha_token, payload.captcha_code)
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
    except IdentityEncryptionError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity-number encryption is not configured correctly.",
        ) from exc


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> LoginResponse:
    _verify_captcha_or_raise(payload.captcha_token, payload.captcha_code)
    try:
        user = authenticate_user(
            db,
            username_or_email=payload.username,
            password=payload.password,
            client_ip=_client_ip(request),
        )
    except (AuthRateLimitExceeded, AuthRateLimitUnavailable) as exc:
        raise _rate_limit_http_error(exc) from exc
    except ValueError as exc:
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


@router.post("/login/verify-otp", response_model=LoginOtpVerifyResponse)
def verify_login_otp(
    payload: LoginOtpVerifyRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> LoginOtpVerifyResponse:
    try:
        user = verify_login_code(
            db, payload.challenge_id, payload.code, client_ip=_client_ip(request)
        )
    except (AuthRateLimitExceeded, AuthRateLimitUnavailable) as exc:
        raise _rate_limit_http_error(exc) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    access_token = create_access_token(
        subject=str(user.id), token_version=user.token_version
    )
    refresh_token = create_refresh_token(
        subject=str(user.id), token_version=user.token_version
    )
    return LoginOtpVerifyResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        username=user.username or user.email,
        password_reset_required=user.must_reset_password,
        message=(
            "Login successful. Reset your temporary password."
            if user.must_reset_password
            else "Login successful."
        ),
    )


@router.post("/refresh", response_model=RefreshTokenResponse)
def refresh_access_token(
    payload: RefreshTokenRequest,
    db: Session = Depends(get_db),
) -> RefreshTokenResponse:
    claims = decode_refresh_token(payload.refresh_token)
    if claims is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The refresh session has expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        user_id = int(claims.subject)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh session.") from None

    user = db.get(User, user_id)
    if (
        user is None
        or user.status != RegistrationStatus.APPROVED.value
        or user.token_version != claims.token_version
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The refresh session is no longer valid. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return RefreshTokenResponse(
        access_token=create_access_token(
            subject=claims.subject, token_version=user.token_version
        ),
        refresh_token=create_refresh_token(
            subject=claims.subject, token_version=user.token_version
        ),
    )


@router.post("/login/resend-otp", response_model=LoginOtpResendResponse)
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


@router.post("/password/forgot", response_model=PasswordResetStartResponse)
def forgot_password(
    payload: PasswordResetRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> PasswordResetStartResponse:
    _verify_captcha_or_raise(payload.captcha_token, payload.captcha_code)
    try:
        challenge_id = start_password_reset(
            db, str(payload.email), client_ip=_client_ip(request)
        )
    except (AuthRateLimitExceeded, AuthRateLimitUnavailable) as exc:
        raise _rate_limit_http_error(exc) from exc
    except EmailDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return PasswordResetStartResponse(
        challenge_id=challenge_id,
        message="If an active account uses that email, a password reset code has been sent.",
    )


@router.post("/password/reset", response_model=PasswordResetCompleteResponse)
def reset_password(
    payload: PasswordResetCompleteRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> PasswordResetCompleteResponse:
    try:
        complete_password_reset(
            db,
            challenge_id=payload.challenge_id,
            code=payload.code,
            new_password=payload.new_password,
            client_ip=_client_ip(request),
        )
    except (AuthRateLimitExceeded, AuthRateLimitUnavailable) as exc:
        raise _rate_limit_http_error(exc) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return PasswordResetCompleteResponse(message="Password reset successfully.")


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
