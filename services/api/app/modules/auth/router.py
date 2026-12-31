"""F1.1 registration/verification and F1.2 login/sessions/logout/recovery endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.client_ip import extract_client_ip
from app.core.config import Settings
from app.core.csrf import verify_csrf_double_submit, verify_origin
from app.core.database import get_auth_db_session
from app.core.email import AuthEmailSender
from app.core.envelope import error_response, get_request_id, success_response
from app.core.errors import AppError
from app.core.rate_limit import InMemoryRateLimiter, hash_rate_limit_identifier
from app.core.security import OtpHmacService, PasswordService, normalize_email
from app.modules.auth.schemas import (
    AuthUserResponse,
    ForgotPasswordRequest,
    GenericAcceptedResponse,
    LoginRequest,
    LoginResponse,
    LogoutAllResponse,
    LogoutResponse,
    MeResponse,
    PasswordResetResponse,
    RegisterRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    RevokeSessionResponse,
    SessionItemResponse,
    VerifyEmailOtpRequest,
    VerifyEmailRequest,
    VerifyEmailResponse,
)
from app.modules.auth.service import (
    complete_password_reset,
    list_sessions,
    login_user,
    logout_all_sessions,
    logout_current_session,
    register_user,
    request_password_reset,
    resend_verification_email,
    resolve_current_session,
    revoke_session_by_id,
    verify_email_otp,
    verify_email_token,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _get_settings_from_state(request: Request) -> Settings:
    return request.app.state.settings


def _get_rate_limiter_from_state(request: Request) -> InMemoryRateLimiter:
    return request.app.state.rate_limiter


def _get_password_service_from_state(request: Request) -> PasswordService:
    return request.app.state.password_service


def _get_otp_hmac_service_from_state(request: Request) -> OtpHmacService:
    return request.app.state.otp_hmac_service


def _get_email_sender_from_state(request: Request) -> AuthEmailSender:
    return request.app.state.email_sender


def _resolve_ip(request: Request, settings: Settings) -> str:
    return extract_client_ip(
        request,
        trusted_proxy_hops=settings.trusted_proxy_hops,
        trusted_proxy_ips=settings.parsed_trusted_proxy_ips,
    )


def _set_auth_cookies(
    response: JSONResponse,
    settings: Settings,
    *,
    session_token: str,
    csrf_token: str,
) -> None:
    secure = settings.effective_cookie_secure
    max_age = settings.session_max_age_seconds
    response.set_cookie(
        key=settings.session_cookie_name,
        value=session_token,
        max_age=max_age,
        path="/",
        secure=secure,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=max_age,
        path="/",
        secure=secure,
        httponly=False,
        samesite="lax",
    )


def _clear_auth_cookies(response: JSONResponse, settings: Settings) -> None:
    secure = settings.effective_cookie_secure
    response.set_cookie(
        key=settings.session_cookie_name,
        value="",
        max_age=0,
        path="/",
        secure=secure,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value="",
        max_age=0,
        path="/",
        secure=secure,
        httponly=False,
        samesite="lax",
    )


def _expired_response_clearing_cookies(
    exc: AppError,
    *,
    request: Request,
    settings: Settings,
    had_session_cookie: bool,
) -> JSONResponse:
    response = error_response(
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
        request_id=get_request_id(request),
    )
    if had_session_cookie:
        _clear_auth_cookies(response, settings)
    return response


@router.post("/register", status_code=202)
def post_register(
    payload: RegisterRequest,
    request: Request,
    session: Session = Depends(get_auth_db_session),
) -> JSONResponse:
    settings = _get_settings_from_state(request)
    verify_origin(request, allowed_origin=settings.web_origin)

    limiter = _get_rate_limiter_from_state(request)
    client_ip = _resolve_ip(request, settings)
    limiter.enforce(
        f"auth:register:ip:{client_ip}",
        limit=settings.register_rate_limit_max,
        window_seconds=settings.register_rate_limit_window_seconds,
    )

    message = register_user(
        session=session,
        password_service=_get_password_service_from_state(request),
        otp_hmac_service=_get_otp_hmac_service_from_state(request),
        email_sender=_get_email_sender_from_state(request),
        display_name=payload.display_name,
        email=payload.email,
        password=payload.password,
    )
    return success_response(
        data=GenericAcceptedResponse(message=message).model_dump(),
        request_id=get_request_id(request),
        status_code=202,
    )


@router.post("/email/resend", status_code=202)
def post_resend_verification(
    payload: ResendVerificationRequest,
    request: Request,
    session: Session = Depends(get_auth_db_session),
) -> JSONResponse:
    settings = _get_settings_from_state(request)
    verify_origin(request, allowed_origin=settings.web_origin)

    limiter = _get_rate_limiter_from_state(request)
    client_ip = _resolve_ip(request, settings)
    limiter.enforce(
        f"auth:resend:ip:{client_ip}",
        limit=settings.auth_ip_rate_limit_max,
        window_seconds=settings.auth_ip_rate_limit_window_seconds,
        scope=client_ip,
    )
    email_key = hash_rate_limit_identifier(normalize_email(payload.email))
    limiter.enforce(
        f"auth:resend:email:{client_ip}:{email_key}",
        limit=settings.challenge_rate_limit_max,
        window_seconds=settings.challenge_rate_limit_window_seconds,
        scope=client_ip,
    )

    message = resend_verification_email(
        session=session,
        otp_hmac_service=_get_otp_hmac_service_from_state(request),
        email_sender=_get_email_sender_from_state(request),
        email=payload.email,
    )
    return success_response(
        data=GenericAcceptedResponse(message=message).model_dump(),
        request_id=get_request_id(request),
        status_code=202,
    )


@router.post("/email/verify", status_code=200)
def post_verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    session: Session = Depends(get_auth_db_session),
) -> JSONResponse:
    settings = _get_settings_from_state(request)
    verify_origin(request, allowed_origin=settings.web_origin)

    data = verify_email_token(session=session, raw_token=payload.token)
    return success_response(
        data=VerifyEmailResponse.model_validate(data).model_dump(),
        request_id=get_request_id(request),
        status_code=200,
    )


@router.post("/email/verify-otp", status_code=200)
def post_verify_email_otp(
    payload: VerifyEmailOtpRequest,
    request: Request,
    session: Session = Depends(get_auth_db_session),
) -> JSONResponse:
    settings = _get_settings_from_state(request)
    verify_origin(request, allowed_origin=settings.web_origin)

    limiter = _get_rate_limiter_from_state(request)
    client_ip = _resolve_ip(request, settings)
    limiter.enforce(
        f"auth:verify-otp:ip:{client_ip}",
        limit=settings.auth_ip_rate_limit_max,
        window_seconds=settings.auth_ip_rate_limit_window_seconds,
        scope=client_ip,
    )
    email_key = hash_rate_limit_identifier(normalize_email(payload.email))
    limiter.enforce(
        f"auth:verify-otp:email:{client_ip}:{email_key}",
        limit=settings.otp_verify_rate_limit_max,
        window_seconds=settings.otp_verify_rate_limit_window_seconds,
        scope=client_ip,
    )

    data = verify_email_otp(
        session=session,
        otp_hmac_service=_get_otp_hmac_service_from_state(request),
        email=payload.email,
        otp_code=payload.otp_code,
    )
    return success_response(
        data=VerifyEmailResponse.model_validate(data).model_dump(),
        request_id=get_request_id(request),
        status_code=200,
    )


@router.post("/login", status_code=200)
def post_login(
    payload: LoginRequest,
    request: Request,
    session: Session = Depends(get_auth_db_session),
) -> JSONResponse:
    settings = _get_settings_from_state(request)
    verify_origin(request, allowed_origin=settings.web_origin)

    limiter = _get_rate_limiter_from_state(request)
    client_ip = _resolve_ip(request, settings)
    # Rate limit BEFORE any Argon2id hashing or DB lookup.
    limiter.enforce(
        f"auth:login:ip:{client_ip}",
        limit=settings.auth_ip_rate_limit_max,
        window_seconds=settings.auth_ip_rate_limit_window_seconds,
        scope=client_ip,
    )
    email_key = hash_rate_limit_identifier(normalize_email(payload.email))
    limiter.enforce(
        f"auth:login:email:{client_ip}:{email_key}",
        limit=settings.login_rate_limit_max,
        window_seconds=settings.login_rate_limit_window_seconds,
        scope=client_ip,
    )

    old_cookie = request.cookies.get(settings.session_cookie_name)
    user_payload, session_token, csrf_token = login_user(
        session=session,
        password_service=_get_password_service_from_state(request),
        email=payload.email,
        password=payload.password,
        old_session_token=old_cookie,
    )
    response = success_response(
        data=LoginResponse(user=AuthUserResponse.model_validate(user_payload)).model_dump(),
        request_id=get_request_id(request),
        status_code=200,
    )
    # Cookies are intentionally issued ONLY after login_user() commits atomically.
    _set_auth_cookies(
        response,
        settings,
        session_token=session_token,
        csrf_token=csrf_token,
    )
    return response


@router.get("/me", status_code=200)
def get_me(
    request: Request,
    session: Session = Depends(get_auth_db_session),
) -> JSONResponse:
    settings = _get_settings_from_state(request)
    raw_cookie = request.cookies.get(settings.session_cookie_name)
    try:
        data = resolve_current_session(session=session, raw_session_token=raw_cookie)
    except AppError as exc:
        if exc.code == "AUTH_SESSION_EXPIRED":
            return _expired_response_clearing_cookies(
                exc,
                request=request,
                settings=settings,
                had_session_cookie=raw_cookie is not None,
            )
        raise

    return success_response(
        data=MeResponse.model_validate(data).model_dump(),
        request_id=get_request_id(request),
        status_code=200,
    )


@router.get("/sessions", status_code=200)
def get_sessions(
    request: Request,
    session: Session = Depends(get_auth_db_session),
) -> JSONResponse:
    settings = _get_settings_from_state(request)
    raw_cookie = request.cookies.get(settings.session_cookie_name)
    try:
        items = list_sessions(session=session, raw_session_token=raw_cookie)
    except AppError as exc:
        if exc.code == "AUTH_SESSION_EXPIRED":
            return _expired_response_clearing_cookies(
                exc,
                request=request,
                settings=settings,
                had_session_cookie=raw_cookie is not None,
            )
        raise

    return success_response(
        data=[SessionItemResponse.model_validate(item).model_dump() for item in items],
        request_id=get_request_id(request),
        status_code=200,
    )


@router.delete("/sessions/{session_id}", status_code=200)
def delete_session(
    session_id: UUID,
    request: Request,
    session: Session = Depends(get_auth_db_session),
) -> JSONResponse:
    settings = _get_settings_from_state(request)
    verify_csrf_double_submit(
        request,
        allowed_origin=settings.web_origin,
        csrf_cookie_name=settings.csrf_cookie_name,
    )
    raw_cookie = request.cookies.get(settings.session_cookie_name)
    try:
        revoked_current = revoke_session_by_id(
            session=session,
            raw_session_token=raw_cookie,
            target_session_id=str(session_id),
        )
    except AppError as exc:
        if exc.code == "AUTH_SESSION_EXPIRED":
            return _expired_response_clearing_cookies(
                exc,
                request=request,
                settings=settings,
                had_session_cookie=raw_cookie is not None,
            )
        raise

    response = success_response(
        data=RevokeSessionResponse(revoked=True).model_dump(),
        request_id=get_request_id(request),
        status_code=200,
    )
    if revoked_current:
        _clear_auth_cookies(response, settings)
    return response


@router.post("/logout", status_code=200)
def post_logout(
    request: Request,
    session: Session = Depends(get_auth_db_session),
) -> JSONResponse:
    settings = _get_settings_from_state(request)
    raw_cookie = request.cookies.get(settings.session_cookie_name)
    # L-06 accepted trade-off: when a session cookie is present, CSRF double-submit
    # is always required (even if stale) to prevent forced-logout CSRF.
    if raw_cookie:
        verify_csrf_double_submit(
            request,
            allowed_origin=settings.web_origin,
            csrf_cookie_name=settings.csrf_cookie_name,
        )
    else:
        verify_origin(request, allowed_origin=settings.web_origin)

    logout_current_session(session=session, raw_session_token=raw_cookie)
    response = success_response(
        data=LogoutResponse(logged_out=True).model_dump(),
        request_id=get_request_id(request),
        status_code=200,
    )
    _clear_auth_cookies(response, settings)
    return response


@router.post("/logout-all", status_code=200)
def post_logout_all(
    request: Request,
    session: Session = Depends(get_auth_db_session),
) -> JSONResponse:
    settings = _get_settings_from_state(request)
    verify_csrf_double_submit(
        request,
        allowed_origin=settings.web_origin,
        csrf_cookie_name=settings.csrf_cookie_name,
    )
    raw_cookie = request.cookies.get(settings.session_cookie_name)
    try:
        revoked_count = logout_all_sessions(session=session, raw_session_token=raw_cookie)
    except AppError as exc:
        if exc.code == "AUTH_SESSION_EXPIRED":
            return _expired_response_clearing_cookies(
                exc,
                request=request,
                settings=settings,
                had_session_cookie=raw_cookie is not None,
            )
        raise

    response = success_response(
        data=LogoutAllResponse(revoked_count=revoked_count).model_dump(),
        request_id=get_request_id(request),
        status_code=200,
    )
    _clear_auth_cookies(response, settings)
    return response


@router.post("/password/forgot", status_code=202)
def post_forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    session: Session = Depends(get_auth_db_session),
) -> JSONResponse:
    settings = _get_settings_from_state(request)
    verify_origin(request, allowed_origin=settings.web_origin)

    limiter = _get_rate_limiter_from_state(request)
    client_ip = _resolve_ip(request, settings)
    limiter.enforce(
        f"auth:pwreset:ip:{client_ip}",
        limit=settings.auth_ip_rate_limit_max,
        window_seconds=settings.auth_ip_rate_limit_window_seconds,
        scope=client_ip,
    )
    email_key = hash_rate_limit_identifier(normalize_email(payload.email))
    limiter.enforce(
        f"auth:pwreset:email:{client_ip}:{email_key}",
        limit=settings.challenge_rate_limit_max,
        window_seconds=settings.challenge_rate_limit_window_seconds,
        scope=client_ip,
    )

    message = request_password_reset(
        session=session,
        email_sender=_get_email_sender_from_state(request),
        email=payload.email,
    )
    return success_response(
        data=GenericAcceptedResponse(message=message).model_dump(),
        request_id=get_request_id(request),
        status_code=202,
    )


@router.post("/password/reset", status_code=200)
def post_reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    session: Session = Depends(get_auth_db_session),
) -> JSONResponse:
    settings = _get_settings_from_state(request)
    verify_origin(request, allowed_origin=settings.web_origin)

    limiter = _get_rate_limiter_from_state(request)
    client_ip = _resolve_ip(request, settings)
    # L-07 accepted trade-off: local dev reuses login_rate_limit_max per IP;
    # trusted edge proxy (F10-M1) is required for trustworthy per-IP limits in pilot/prod.
    limiter.enforce(
        f"auth:pwreset:confirm:{client_ip}",
        limit=settings.login_rate_limit_max,
        window_seconds=settings.login_rate_limit_window_seconds,
    )

    message = complete_password_reset(
        session=session,
        password_service=_get_password_service_from_state(request),
        raw_token=payload.token,
        new_password=payload.new_password,
    )
    response = success_response(
        data=PasswordResetResponse(message=message).model_dump(),
        request_id=get_request_id(request),
        status_code=200,
    )
    _clear_auth_cookies(response, settings)
    return response
