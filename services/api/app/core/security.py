"""Password hashing (Argon2id RFC 9106), dummy verification, and CSPRNG tokens.

Token representation (approved UDR-002):
- Raw entropy: 32 bytes from `secrets.token_bytes(32)`
- Transport token: 43-char URL-safe unpadded base64url string
- DB digest: 32-byte `hashlib.sha256(raw_bytes).digest()` (`BYTEA`)
"""

import base64
import hashlib
import hmac
import re
import secrets
from uuid import UUID

from argon2 import PasswordHasher, exceptions
from argon2.profiles import RFC_9106_LOW_MEMORY

from app.core.errors import AppError

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
OPAQUE_TOKEN_BYTES = 32
OPAQUE_TOKEN_B64_LEN = 43
OTP_LENGTH = 6
MIN_OTP_HMAC_KEY_BYTES = 32

_BASE64URL_43_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_OTP_6_DIGIT_RE = re.compile(r"^\d{6}$")


def validate_password_policy(password: str) -> str:
    """Validate approved 12–128 char policy without altering or truncating input."""
    if not isinstance(password, str) or not password.strip():
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Password cannot be empty or whitespace only.",
            details=[{"field": "password", "message": "Enter a non-empty passphrase."}],
        )
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message=f"Password must be at least {MIN_PASSWORD_LENGTH} characters.",
            details=[
                {
                    "field": "password",
                    "message": f"Use at least {MIN_PASSWORD_LENGTH} characters.",
                }
            ],
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message=f"Password must be at most {MAX_PASSWORD_LENGTH} characters.",
            details=[
                {
                    "field": "password",
                    "message": f"Use at most {MAX_PASSWORD_LENGTH} characters.",
                }
            ],
        )
    return password


def create_production_password_hasher() -> PasswordHasher:
    """Return the approved RFC 9106 low-memory Argon2id hasher."""
    return PasswordHasher.from_parameters(RFC_9106_LOW_MEMORY)


class PasswordService:
    """Argon2id wrapper with startup dummy hash using equivalent parameters."""

    def __init__(self, hasher: PasswordHasher | None = None) -> None:
        self._hasher = hasher if hasher is not None else create_production_password_hasher()
        # Computed once with the exact same parameters to equalize missing-user timing.
        self._dummy_hash = self._hasher.hash(secrets.token_urlsafe(32))

    def hash_password(self, password: str) -> str:
        validate_password_policy(password)
        return self._hasher.hash(password)

    def verify_password(self, stored_hash: str, candidate_password: str) -> bool:
        try:
            return self._hasher.verify(stored_hash, candidate_password)
        except (
            exceptions.VerifyMismatchError,
            exceptions.InvalidHashError,
            exceptions.VerificationError,
        ):
            return False

    def verify_dummy(self, candidate_password: str) -> bool:
        """Execute an equivalent Argon2id verify when no matching account exists."""
        self.verify_password(self._dummy_hash, candidate_password)
        return False

    def needs_rehash(self, stored_hash: str) -> bool:
        try:
            return self._hasher.check_needs_rehash(stored_hash)
        except exceptions.InvalidHashError:
            return True


def generate_opaque_token() -> tuple[str, bytes]:
    """Generate `(base64url_43_token, sha256_digest_32_bytes)` using OS CSPRNG."""
    raw = secrets.token_bytes(OPAQUE_TOKEN_BYTES)
    encoded = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    digest = hashlib.sha256(raw).digest()
    return encoded, digest


def decode_and_hash_opaque_token(token: str, *, error_code: str = "AUTH_TOKEN_INVALID") -> bytes:
    """Strictly decode a 43-char unpadded base64url token to a 32-byte SHA-256 digest."""
    if not isinstance(token, str) or not _BASE64URL_43_RE.match(token):
        raise AppError(
            status_code=400 if error_code == "AUTH_TOKEN_INVALID" else 401,
            code=error_code,
            message="The provided token is invalid or expired.",
        )
    try:
        raw = base64.urlsafe_b64decode(f"{token}=")
    except (ValueError, TypeError) as exc:
        raise AppError(
            status_code=400 if error_code == "AUTH_TOKEN_INVALID" else 401,
            code=error_code,
            message="The provided token is invalid or expired.",
        ) from exc

    if len(raw) != OPAQUE_TOKEN_BYTES:
        raise AppError(
            status_code=400 if error_code == "AUTH_TOKEN_INVALID" else 401,
            code=error_code,
            message="The provided token is invalid or expired.",
        )

    # Reject non-canonical trailing padding bits by checking round-trip encoding.
    canonical = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    if not hmac.compare_digest(canonical, token):
        raise AppError(
            status_code=400 if error_code == "AUTH_TOKEN_INVALID" else 401,
            code=error_code,
            message="The provided token is invalid or expired.",
        )

    return hashlib.sha256(raw).digest()


def constant_time_equals(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def normalize_email(email: str) -> str:
    return email.strip().lower()


def generate_email_otp() -> str:
    """Generate a zero-padded 6-digit OTP using OS CSPRNG."""
    return f"{secrets.randbelow(1_000_000):06d}"


def validate_otp_format(otp_code: str) -> str:
    """Strictly validate a 6-digit ASCII numeric OTP code."""
    if not isinstance(otp_code, str) or not _OTP_6_DIGIT_RE.match(otp_code):
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Enter a valid 6-digit verification code.",
            details=[{"field": "otp_code", "message": "Enter the 6-digit numeric code."}],
        )
    return otp_code


class OtpHmacService:
    """Domain-separated keyed HMAC-SHA256 digest service for 6-digit OTPs (OD-A01)."""

    def __init__(self, key: bytes) -> None:
        if len(key) < MIN_OTP_HMAC_KEY_BYTES:
            raise ValueError(f"OTP HMAC key must be at least {MIN_OTP_HMAC_KEY_BYTES} bytes.")
        self._key = key
        # Process-local dummy identifiers for constant-work mismatch equalization.
        self._dummy_user_id = "00000000-0000-0000-0000-000000000000"
        self._dummy_challenge_id = "00000000-0000-0000-0000-000000000000"

    def compute_digest(
        self,
        *,
        user_id: str | UUID,
        challenge_id: str | UUID,
        otp_code: str,
        purpose: str = "email_verify",
    ) -> bytes:
        validate_otp_format(otp_code)
        message = f"{purpose}:{user_id}:{challenge_id}:{otp_code}".encode()
        return hmac.new(self._key, message, hashlib.sha256).digest()

    def compute_dummy_digest(self, *, otp_code: str) -> bytes:
        """Perform equivalent HMAC computation when no live challenge exists."""
        return self.compute_digest(
            user_id=self._dummy_user_id,
            challenge_id=self._dummy_challenge_id,
            otp_code=otp_code,
        )


def build_otp_hmac_service(
    *,
    app_env: str,
    configured_key: str | None,
) -> OtpHmacService:
    """Construct OtpHmacService (fail-closed in staging/production; ephemeral key in dev/test)."""
    cleaned = configured_key.strip() if configured_key else ""
    if cleaned:
        key_bytes = cleaned.encode("utf-8")
        if len(key_bytes) < MIN_OTP_HMAC_KEY_BYTES:
            raise RuntimeError(f"MMM_OTP_HMAC_KEY must be at least {MIN_OTP_HMAC_KEY_BYTES} bytes.")
        return OtpHmacService(key_bytes)
    if app_env in {"staging", "production"}:
        raise RuntimeError("MMM_OTP_HMAC_KEY must be configured in staging or production.")
    return OtpHmacService(secrets.token_bytes(MIN_OTP_HMAC_KEY_BYTES))
