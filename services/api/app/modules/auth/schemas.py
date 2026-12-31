"""Pydantic 2 DTOs for F1.1 registration/verification and F1.2 login/sessions/recovery."""

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_EMAIL_RE = re.compile(r"^[^@\s\x00-\x1f\x7f]+@[^@\s\x00-\x1f\x7f]+\.[^@\s\x00-\x1f\x7f]+$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_OTP_RE = re.compile(r"^\d{6}$")


def _validate_email_format(value: str) -> str:
    trimmed = value.strip()
    if not trimmed or len(trimmed) > 320 or not _EMAIL_RE.match(trimmed):
        raise ValueError("Enter a valid email address.")
    local, _, domain = trimmed.partition("@")
    if (
        len(local) > 64
        or len(domain) > 255
        or ".." in domain
        or domain.startswith(".")
        or domain.endswith(".")
    ):
        raise ValueError("Enter a valid email address.")
    return trimmed


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1, max_length=150)
    email: str = Field(min_length=3, max_length=320)
    # Exact policy (12-128, non-whitespace-only) is enforced in service.py via
    # validate_password_policy() so one source of truth governs all auth flows.
    password: str
    confirm_password: str | None = None

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed or _CONTROL_CHARS_RE.search(trimmed):
            raise ValueError("Enter a valid display name.")
        return trimmed

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        return _validate_email_format(value)

    @model_validator(mode="after")
    def verify_confirm_password_matches(self) -> "RegisterRequest":
        if self.confirm_password is not None and self.confirm_password != self.password:
            raise ValueError("Passphrases do not match.")
        return self


class ResendVerificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=320)

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        return _validate_email_format(value)


class VerifyEmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=128)


class VerifyEmailOtpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=320)
    otp_code: str = Field(min_length=6, max_length=6)

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        return _validate_email_format(value)

    @field_validator("otp_code")
    @classmethod
    def clean_otp_code(cls, value: str) -> str:
        if not _OTP_RE.match(value):
            raise ValueError("Enter the 6-digit numeric verification code.")
        return value


class GenericAcceptedResponse(BaseModel):
    message: str


class VerifyEmailResponse(BaseModel):
    account_status: str
    email_verified: bool


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=320)
    # Intentionally omit min_length=12 so bad passwords follow timing-equalized 401.
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        return _validate_email_format(value)


class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=320)

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        return _validate_email_format(value)


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=128)
    new_password: str


class AuthUserResponse(BaseModel):
    """OD-01 Option A identity projection (no display_name/email without new RPC)."""

    id: str
    account_status: str
    email_verified: bool


class LoginResponse(BaseModel):
    user: AuthUserResponse


class MeResponse(BaseModel):
    id: str
    account_status: str
    email_verified: bool
    session_id: str
    idle_expires_at: str
    absolute_expires_at: str


class SessionItemResponse(BaseModel):
    id: str
    created_at: str
    last_seen_at: str
    idle_expires_at: str
    absolute_expires_at: str
    is_current: bool


class LogoutResponse(BaseModel):
    logged_out: bool


class RevokeSessionResponse(BaseModel):
    revoked: bool


class LogoutAllResponse(BaseModel):
    revoked_count: int


class PasswordResetResponse(BaseModel):
    message: str
