"""F1.1/F1.2.1 registration/dual verification and F1.2 login/sessions/recovery service.

Uses approved PostgreSQL 0001 and additive 0002a_email_otp RPCs (`mmm_auth_app` pool only):
- F1.1/F1.2.1: register_pending_user_with_link_and_otp, lock_pending_user_for_resend,
  issue_email_verification_bundle, complete_email_verification_and_revoke_otps,
  get_live_email_otp_for_verify, verify_email_otp_attempt
- F1.2: lookup_login_credential, create_user_session, resolve_user_session,
  list_user_sessions, revoke_user_session (both overloads), revoke_all_user_sessions,
  issue_password_reset_challenge, complete_password_reset

Raw session, verification, reset tokens, and 6-digit OTPs exist in Python memory
ONLY during cookie issuance or post-commit email delivery and are never persisted
in PostgreSQL, logs, exceptions, or JSON bodies.
"""

import logging
import time
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.email import AuthEmailSender, EmailDeliveryResult
from app.core.errors import AppError
from app.core.security import (
    OtpHmacService,
    PasswordService,
    decode_and_hash_opaque_token,
    generate_email_otp,
    generate_opaque_token,
    normalize_email,
    validate_otp_format,
    validate_password_policy,
)

GENERIC_VERIFICATION_MESSAGE = (
    "If the account is eligible, a verification code and link have been sent."
)
GENERIC_OTP_INVALID_MESSAGE = (
    "This verification code or link is invalid or has expired. Request a new one to continue."
)
GENERIC_PASSWORD_RESET_MESSAGE = "If the account is eligible, a password reset link has been sent."
GENERIC_INVALID_CREDENTIALS_MESSAGE = "Invalid email or password."
GENERIC_SESSION_EXPIRED_MESSAGE = "Your session has expired. Please sign in again."
GENERIC_RESET_TOKEN_INVALID_MESSAGE = "This password reset link is invalid or has expired."

_RETRYABLE_PG_SQLSTATES = frozenset({"40P01", "40001"})
_MAX_TX_ATTEMPTS = 3


_logger = logging.getLogger("mmm.api")


def _log_delivery_outcome(kind: str, result: EmailDeliveryResult | None) -> None:
    """Emit secret-free delivery metadata (never recipient, token, OTP, or body)."""
    if result is None:
        return
    level = logging.INFO if result.accepted else logging.WARNING
    _logger.log(
        level,
        "auth_email_delivery kind=%s provider=%s status=%s accepted=%s error_code=%s",
        kind,
        result.provider,
        result.status,
        result.accepted,
        result.error_code or "NONE",
        extra={"event": "auth_email_delivery"},
    )


def _is_retryable_tx_error(exc: DBAPIError) -> bool:
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return isinstance(sqlstate, str) and sqlstate in _RETRYABLE_PG_SQLSTATES


def _to_iso_utc(value: object) -> str:
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
        return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return str(value)


def _map_verification_db_error(exc: DBAPIError) -> AppError:
    raw = str(getattr(exc, "orig", exc))
    if "AUTH_OTP_INVALID" in raw:
        return AppError(
            status_code=400,
            code="AUTH_OTP_INVALID",
            message=GENERIC_OTP_INVALID_MESSAGE,
        )
    if "AUTH_TOKEN_INVALID" in raw:
        return AppError(
            status_code=400,
            code="AUTH_TOKEN_INVALID",
            message="The verification link is invalid or has expired.",
        )
    if "VALIDATION_ERROR" in raw:
        return AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="One or more fields are invalid.",
        )
    return AppError(
        status_code=500,
        code="INTERNAL_ERROR",
        message="Unable to complete verification right now.",
    )


def _map_session_db_error(exc: DBAPIError) -> AppError:
    raw = str(getattr(exc, "orig", exc))
    if "AUTH_SESSION_EXPIRED" in raw:
        return AppError(
            status_code=401,
            code="AUTH_SESSION_EXPIRED",
            message=GENERIC_SESSION_EXPIRED_MESSAGE,
        )
    if "AUTH_INVALID_CREDENTIALS" in raw:
        return AppError(
            status_code=401,
            code="AUTH_INVALID_CREDENTIALS",
            message=GENERIC_INVALID_CREDENTIALS_MESSAGE,
        )
    return AppError(
        status_code=500,
        code="INTERNAL_ERROR",
        message="Unable to complete authentication right now.",
    )


def _map_reset_db_error(exc: DBAPIError) -> AppError:
    raw = str(getattr(exc, "orig", exc))
    if "AUTH_TOKEN_INVALID" in raw:
        return AppError(
            status_code=400,
            code="AUTH_TOKEN_INVALID",
            message=GENERIC_RESET_TOKEN_INVALID_MESSAGE,
        )
    if "VALIDATION_ERROR" in raw:
        return AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="One or more fields are invalid.",
        )
    return AppError(
        status_code=500,
        code="INTERNAL_ERROR",
        message="Unable to complete password reset right now.",
    )


def _decode_session_digest(raw_session_token: str | None) -> bytes:
    if not raw_session_token:
        raise AppError(
            status_code=401,
            code="AUTH_SESSION_EXPIRED",
            message=GENERIC_SESSION_EXPIRED_MESSAGE,
        )
    return decode_and_hash_opaque_token(raw_session_token, error_code="AUTH_SESSION_EXPIRED")


def _try_decode_optional_session_digest(raw_session_token: str | None) -> bytes | None:
    if not raw_session_token:
        return None
    try:
        return decode_and_hash_opaque_token(raw_session_token, error_code="AUTH_SESSION_EXPIRED")
    except AppError:
        return None


def register_user(
    *,
    session: Session,
    password_service: PasswordService,
    otp_hmac_service: OtpHmacService,
    email_sender: AuthEmailSender,
    display_name: str,
    email: str,
    password: str,
) -> str:
    """Create a `PENDING_EMAIL` account with link + 6-digit OTP atomically."""
    validate_password_policy(password)
    normalized = normalize_email(email)
    password_hash = password_service.hash_password(password)
    user_id = uuid4()
    otp_challenge_id = uuid4()
    raw_token, link_digest = generate_opaque_token()
    raw_otp = generate_email_otp()
    otp_digest = otp_hmac_service.compute_digest(
        user_id=user_id,
        challenge_id=otp_challenge_id,
        otp_code=raw_otp,
    )

    should_send = False
    try:
        result = session.execute(
            text(
                "SELECT mmm.register_pending_user_with_link_and_otp("
                ":user_id, :otp_challenge_id, :display_name, :email, "
                ":normalized_email, :password_hash, :link_digest, :otp_digest)"
            ),
            {
                "user_id": user_id,
                "otp_challenge_id": otp_challenge_id,
                "display_name": display_name,
                "email": email,
                "normalized_email": normalized,
                "password_hash": password_hash,
                "link_digest": link_digest,
                "otp_digest": otp_digest,
            },
        )
        should_send = bool(result.scalar_one())
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        raise _map_verification_db_error(exc) from None
    except SQLAlchemyError:
        session.rollback()
        raise AppError(
            status_code=500,
            code="INTERNAL_ERROR",
            message="Unable to complete registration right now.",
        ) from None

    # Post-commit, in-memory delivery only when DB confirms a brand-new insert.
    # Never fail the generic 202 response on transient sink failure (user can resend).
    if should_send:
        try:
            delivery = email_sender.send_verification_email(
                recipient=email,
                raw_token=raw_token,
                raw_otp=raw_otp,
            )
            _log_delivery_outcome("email_verification", delivery)
        except Exception as exc:
            # Never log raw token, OTP, credentials, or recipient details here.
            _logger.warning(
                "auth_email_delivery kind=email_verification status=FAILED_EXCEPTION error_type=%s",
                type(exc).__name__,
                extra={"event": "auth_email_delivery", "error_type": type(exc).__name__},
            )

    return GENERIC_VERIFICATION_MESSAGE


def resend_verification_email(
    *,
    session: Session,
    otp_hmac_service: OtpHmacService,
    email_sender: AuthEmailSender,
    email: str,
) -> str:
    """Re-issue combined link + OTP bundle (DB enforces 60s cooldown) with generic 202."""
    normalized = normalize_email(email)
    raw_token, link_digest = generate_opaque_token()
    raw_otp = generate_email_otp()
    otp_challenge_id = uuid4()

    should_send = False
    try:
        locked_user_id = session.execute(
            text("SELECT user_id FROM mmm.lock_pending_user_for_resend(:normalized_email)"),
            {"normalized_email": normalized},
        ).scalar_one_or_none()

        if locked_user_id is not None:
            otp_digest = otp_hmac_service.compute_digest(
                user_id=locked_user_id,
                challenge_id=otp_challenge_id,
                otp_code=raw_otp,
            )
            should_send = bool(
                session.execute(
                    text(
                        "SELECT mmm.issue_email_verification_bundle("
                        ":user_id, :link_digest, :otp_challenge_id, :otp_digest)"
                    ),
                    {
                        "user_id": locked_user_id,
                        "link_digest": link_digest,
                        "otp_challenge_id": otp_challenge_id,
                        "otp_digest": otp_digest,
                    },
                ).scalar_one()
            )
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        raise _map_verification_db_error(exc) from None
    except SQLAlchemyError:
        session.rollback()
        raise AppError(
            status_code=500,
            code="INTERNAL_ERROR",
            message="Unable to process verification request right now.",
        ) from None

    if should_send:
        try:
            delivery = email_sender.send_verification_email(
                recipient=email,
                raw_token=raw_token,
                raw_otp=raw_otp,
            )
            _log_delivery_outcome("email_verification", delivery)
        except Exception as exc:
            _logger.warning(
                "auth_email_delivery kind=email_verification status=FAILED_EXCEPTION error_type=%s",
                type(exc).__name__,
                extra={"event": "auth_email_delivery", "error_type": type(exc).__name__},
            )

    return GENERIC_VERIFICATION_MESSAGE


def verify_email_token(
    *,
    session: Session,
    raw_token: str,
) -> dict[str, object]:
    """Consume a single-use verification token and revoke sibling OTP challenges."""
    token_digest = decode_and_hash_opaque_token(raw_token, error_code="AUTH_TOKEN_INVALID")

    try:
        row = session.execute(
            text(
                "SELECT account_status, email_verified_at "
                "FROM mmm.complete_email_verification_and_revoke_otps(:token_digest)"
            ),
            {"token_digest": token_digest},
        ).one_or_none()
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        raise _map_verification_db_error(exc) from None
    except SQLAlchemyError:
        session.rollback()
        raise AppError(
            status_code=500,
            code="INTERNAL_ERROR",
            message="Unable to complete verification right now.",
        ) from None

    if row is None or row[0] != "ACTIVE" or row[1] is None:
        raise AppError(
            status_code=400,
            code="AUTH_TOKEN_INVALID",
            message="The verification link is invalid or has expired.",
        )

    return {
        "account_status": str(row[0]),
        "email_verified": True,
    }


def verify_email_otp(
    *,
    session: Session,
    otp_hmac_service: OtpHmacService,
    email: str,
    otp_code: str,
) -> dict[str, object]:
    """Verify a 6-digit email OTP, committing failed attempt increments atomically."""
    validate_otp_format(otp_code)
    normalized = normalize_email(email)

    row = None
    try:
        live = session.execute(
            text(
                "SELECT user_id, challenge_id "
                "FROM mmm.get_live_email_otp_for_verify(:normalized_email)"
            ),
            {"normalized_email": normalized},
        ).one_or_none()

        if live is None:
            otp_hmac_service.compute_dummy_digest(otp_code=otp_code)
            session.commit()
        else:
            user_id, challenge_id = live
            otp_digest = otp_hmac_service.compute_digest(
                user_id=user_id,
                challenge_id=challenge_id,
                otp_code=otp_code,
            )
            row = session.execute(
                text(
                    "SELECT verified, account_status, email_verified_at "
                    "FROM mmm.verify_email_otp_attempt(:user_id, :challenge_id, :otp_digest)"
                ),
                {
                    "user_id": user_id,
                    "challenge_id": challenge_id,
                    "otp_digest": otp_digest,
                },
            ).one_or_none()
            # MUST commit even on mismatch so attempt_count increments & 5-attempt lockout persist.
            session.commit()
    except DBAPIError as exc:
        session.rollback()
        raise _map_verification_db_error(exc) from None
    except SQLAlchemyError:
        session.rollback()
        raise AppError(
            status_code=500,
            code="INTERNAL_ERROR",
            message="Unable to complete verification right now.",
        ) from None

    if row is None or not bool(row[0]) or row[1] != "ACTIVE" or row[2] is None:
        raise AppError(
            status_code=400,
            code="AUTH_OTP_INVALID",
            message=GENERIC_OTP_INVALID_MESSAGE,
        )

    return {
        "account_status": str(row[1]),
        "email_verified": True,
    }


def login_user(
    *,
    session: Session,
    password_service: PasswordService,
    email: str,
    password: str,
    old_session_token: str | None = None,
) -> tuple[dict[str, object], str, str]:
    """Authenticate an ACTIVE verified user and issue a brand-new session + CSRF token.

    Timing equalization:
    - Existing rows returned by `lookup_login_credential` (PENDING_EMAIL, ACTIVE,
      SUSPENDED, LOCKED) ALWAYS execute Argon2id `verify_password()` BEFORE
      checking account status or email verification.
    - Missing emails (and DEACTIVATED rows filtered out by 0001) execute
      `verify_dummy()` using equivalent RFC 9106 Argon2id parameters.

    Old-cookie rotation & transaction atomicity:
    - Why `revoke_user_session(old)` + `create_user_session(new)` instead of
      `rotate_user_session()`: `rotate_user_session()` calls
      `validate_session_for_operation(..., TRUE)`, which raises on expired,
      revoked, or non-matching stale cookies and would block a valid fresh login.
    - Both RPCs run inside the SAME database transaction so a failure in
      `create_user_session()` rolls back old-session revocation as well; cookies
      are emitted by the router ONLY after `session.commit()` succeeds.
    - Absent / malformed / missing / expired / already-revoked old cookies
      continue with fresh login; unexpected DB/RPC errors fail closed (500).
    - Bounded retry (max 3 attempts) applies ONLY to PostgreSQL 40P01/40001
      deadlock/serialization conflicts (M-02 AB/BA cross-user stale cookie case).
    """
    normalized = normalize_email(email)
    try:
        cred_row = session.execute(
            text(
                "SELECT user_id, password_hash, account_status, email_verified_at, "
                "credential_version "
                "FROM mmm.lookup_login_credential(:normalized_email)"
            ),
            {"normalized_email": normalized},
        ).one_or_none()
        # End the read snapshot before CPU-bound Argon2id verification.
        session.rollback()
    except DBAPIError as exc:
        session.rollback()
        raise _map_session_db_error(exc) from None
    except SQLAlchemyError:
        session.rollback()
        raise AppError(
            status_code=500,
            code="INTERNAL_ERROR",
            message="Unable to complete sign-in right now.",
        ) from None

    if cred_row is None:
        password_service.verify_dummy(password)
        raise AppError(
            status_code=401,
            code="AUTH_INVALID_CREDENTIALS",
            message=GENERIC_INVALID_CREDENTIALS_MESSAGE,
        )

    user_id, stored_hash, account_status, email_verified_at, credential_version = cred_row
    password_ok = password_service.verify_password(str(stored_hash), password)

    if not password_ok or account_status != "ACTIVE" or email_verified_at is None:
        raise AppError(
            status_code=401,
            code="AUTH_INVALID_CREDENTIALS",
            message=GENERIC_INVALID_CREDENTIALS_MESSAGE,
        )

    old_digest = _try_decode_optional_session_digest(old_session_token)
    new_session_token, new_session_digest = generate_opaque_token()
    new_csrf_token, _ = generate_opaque_token()

    session_row = None
    for attempt in range(1, _MAX_TX_ATTEMPTS + 1):
        try:
            if old_digest is not None:
                # Overload 1 returns FALSE for missing/expired/already-revoked without raising.
                # Unexpected DB/RPC errors MUST fail closed (rollback + 500, zero new cookies).
                session.execute(
                    text("SELECT mmm.revoke_user_session(:old_digest)"),
                    {"old_digest": old_digest},
                )

            session_row = session.execute(
                text(
                    "SELECT id, user_id "
                    "FROM mmm.create_user_session(:user_id, :session_digest, :cred_ver)"
                ),
                {
                    "user_id": user_id,
                    "session_digest": new_session_digest,
                    "cred_ver": int(credential_version),
                },
            ).one_or_none()
            session.commit()
            break
        except DBAPIError as exc:
            session.rollback()
            if _is_retryable_tx_error(exc) and attempt < _MAX_TX_ATTEMPTS:
                time.sleep(0.01 * attempt)
                continue
            raise _map_session_db_error(exc) from None
        except SQLAlchemyError:
            session.rollback()
            raise AppError(
                status_code=500,
                code="INTERNAL_ERROR",
                message="Unable to complete sign-in right now.",
            ) from None

    if session_row is None:
        raise AppError(
            status_code=401,
            code="AUTH_INVALID_CREDENTIALS",
            message=GENERIC_INVALID_CREDENTIALS_MESSAGE,
        )

    user_payload: dict[str, object] = {
        "id": str(user_id),
        "account_status": str(account_status),
        "email_verified": True,
    }
    return user_payload, new_session_token, new_csrf_token


def resolve_current_session(
    *,
    session: Session,
    raw_session_token: str | None,
) -> dict[str, object]:
    """Resolve current authenticated user and session strictly from PostgreSQL."""
    digest = _decode_session_digest(raw_session_token)
    try:
        row = session.execute(
            text(
                "SELECT session_id, user_id, account_status, email_verified_at, "
                "idle_expires_at, absolute_expires_at "
                "FROM mmm.resolve_user_session(:session_digest)"
            ),
            {"session_digest": digest},
        ).one_or_none()
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        raise _map_session_db_error(exc) from None
    except SQLAlchemyError:
        session.rollback()
        raise AppError(
            status_code=500,
            code="INTERNAL_ERROR",
            message="Unable to verify session right now.",
        ) from None

    if row is None or row[2] != "ACTIVE" or row[3] is None:
        raise AppError(
            status_code=401,
            code="AUTH_SESSION_EXPIRED",
            message=GENERIC_SESSION_EXPIRED_MESSAGE,
        )

    return {
        "id": str(row[1]),
        "account_status": str(row[2]),
        "email_verified": True,
        "session_id": str(row[0]),
        "idle_expires_at": _to_iso_utc(row[4]),
        "absolute_expires_at": _to_iso_utc(row[5]),
    }


def list_sessions(
    *,
    session: Session,
    raw_session_token: str | None,
) -> list[dict[str, object]]:
    """List live sessions owned by the authenticated user (never returns digests)."""
    digest = _decode_session_digest(raw_session_token)
    try:
        rows = session.execute(
            text(
                "SELECT id, created_at, last_seen_at, idle_expires_at, "
                "absolute_expires_at, is_current "
                "FROM mmm.list_user_sessions(:session_digest)"
            ),
            {"session_digest": digest},
        ).all()
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        raise _map_session_db_error(exc) from None
    except SQLAlchemyError:
        session.rollback()
        raise AppError(
            status_code=500,
            code="INTERNAL_ERROR",
            message="Unable to load active sessions right now.",
        ) from None

    return [
        {
            "id": str(r[0]),
            "created_at": _to_iso_utc(r[1]),
            "last_seen_at": _to_iso_utc(r[2]),
            "idle_expires_at": _to_iso_utc(r[3]),
            "absolute_expires_at": _to_iso_utc(r[4]),
            "is_current": bool(r[5]),
        }
        for r in rows
    ]


def revoke_session_by_id(
    *,
    session: Session,
    raw_session_token: str | None,
    target_session_id: str,
) -> bool:
    """Revoke one owned session; returns True if the caller revoked their current session.

    Missing or cross-user target session IDs raise 404 SESSION_NOT_FOUND.
    Retries whole transaction up to 3 attempts on PostgreSQL 40P01/40001 to
    handle concurrent FOR SHARE -> FOR UPDATE lock-upgrade deadlocks (M-01).
    """
    digest = _decode_session_digest(raw_session_token)
    current_rows: list[object] = []
    revoked = False
    for attempt in range(1, _MAX_TX_ATTEMPTS + 1):
        try:
            current_rows = list(
                session.execute(
                    text("SELECT id, is_current FROM mmm.list_user_sessions(:session_digest)"),
                    {"session_digest": digest},
                ).all()
            )
            revoked = bool(
                session.execute(
                    text("SELECT mmm.revoke_user_session(:session_digest, :target_session_id)"),
                    {
                        "session_digest": digest,
                        "target_session_id": target_session_id,
                    },
                ).scalar_one()
            )
            session.commit()
            break
        except DBAPIError as exc:
            session.rollback()
            if _is_retryable_tx_error(exc) and attempt < _MAX_TX_ATTEMPTS:
                time.sleep(0.01 * attempt)
                continue
            raise _map_session_db_error(exc) from None
        except SQLAlchemyError:
            session.rollback()
            raise AppError(
                status_code=500,
                code="INTERNAL_ERROR",
                message="Unable to revoke session right now.",
            ) from None

    if not revoked:
        raise AppError(
            status_code=404,
            code="SESSION_NOT_FOUND",
            message="Session not found.",
        )

    return any(str(r[0]) == str(target_session_id) and bool(r[1]) for r in current_rows)  # type: ignore[index]


def logout_current_session(
    *,
    session: Session,
    raw_session_token: str | None,
) -> None:
    """Idempotently revoke the presented session cookie if valid format."""
    digest = _try_decode_optional_session_digest(raw_session_token)
    if digest is None:
        return

    try:
        session.execute(
            text("SELECT mmm.revoke_user_session(:session_digest)"),
            {"session_digest": digest},
        )
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        raise _map_session_db_error(exc) from None
    except SQLAlchemyError:
        session.rollback()
        raise AppError(
            status_code=500,
            code="INTERNAL_ERROR",
            message="Unable to sign out right now.",
        ) from None


def logout_all_sessions(
    *,
    session: Session,
    raw_session_token: str | None,
) -> int:
    """Atomically revoke ALL live sessions for the user, including the current session."""
    digest = _decode_session_digest(raw_session_token)
    try:
        count = int(
            session.execute(
                text("SELECT mmm.revoke_all_user_sessions(:session_digest)"),
                {"session_digest": digest},
            ).scalar_one()
        )
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        raise _map_session_db_error(exc) from None
    except SQLAlchemyError:
        session.rollback()
        raise AppError(
            status_code=500,
            code="INTERNAL_ERROR",
            message="Unable to sign out of all sessions right now.",
        ) from None

    return count


def request_password_reset(
    *,
    session: Session,
    email_sender: AuthEmailSender,
    email: str,
) -> str:
    """Issue a 30m reset challenge (60s DB cooldown, ACTIVE only) with generic 202."""
    normalized = normalize_email(email)
    raw_token, token_digest = generate_opaque_token()

    should_send = False
    try:
        should_send = bool(
            session.execute(
                text("SELECT mmm.issue_password_reset_challenge(:normalized_email, :token_digest)"),
                {
                    "normalized_email": normalized,
                    "token_digest": token_digest,
                },
            ).scalar_one()
        )
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        raise _map_reset_db_error(exc) from None
    except SQLAlchemyError:
        session.rollback()
        raise AppError(
            status_code=500,
            code="INTERNAL_ERROR",
            message="Unable to process password reset request right now.",
        ) from None

    if should_send:
        try:
            delivery = email_sender.send_password_reset_email(recipient=email, raw_token=raw_token)
            _log_delivery_outcome("password_reset", delivery)
        except Exception as exc:
            _logger.warning(
                "auth_email_delivery kind=password_reset status=FAILED_EXCEPTION error_type=%s",
                type(exc).__name__,
                extra={"event": "auth_email_delivery", "error_type": type(exc).__name__},
            )

    return GENERIC_PASSWORD_RESET_MESSAGE


def complete_password_reset(
    *,
    session: Session,
    password_service: PasswordService,
    raw_token: str,
    new_password: str,
) -> str:
    """Consume single-use reset token, bump credential_version, and revoke ALL sessions."""
    validate_password_policy(new_password)
    token_digest = decode_and_hash_opaque_token(raw_token, error_code="AUTH_TOKEN_INVALID")
    new_password_hash = password_service.hash_password(new_password)

    try:
        ok = bool(
            session.execute(
                text("SELECT mmm.complete_password_reset(:token_digest, :new_password_hash)"),
                {
                    "token_digest": token_digest,
                    "new_password_hash": new_password_hash,
                },
            ).scalar_one()
        )
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        raise _map_reset_db_error(exc) from None
    except SQLAlchemyError:
        session.rollback()
        raise AppError(
            status_code=500,
            code="INTERNAL_ERROR",
            message="Unable to reset password right now.",
        ) from None

    if not ok:
        raise AppError(
            status_code=400,
            code="AUTH_TOKEN_INVALID",
            message=GENERIC_RESET_TOKEN_INVALID_MESSAGE,
        )

    return "Password updated."
