"""SQLAlchemy 2.x foundation models for identity, auth, and sessions (Revision 0001)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import PG_CLOCK_TIMESTAMP, PG_GEN_RANDOM_UUID, Base

ACCOUNT_STATUSES = ("PENDING_EMAIL", "ACTIVE", "SUSPENDED", "LOCKED", "DEACTIVATED")


class User(Base):
    """Core user account record (`mmm.users`)."""

    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    display_name: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    normalized_email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    account_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text("'PENDING_EMAIL'"),
    )
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    credential_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("1"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )

    __table_args__ = (
        CheckConstraint("btrim(display_name) <> ''", name="display_name_not_blank"),
        CheckConstraint(
            "normalized_email = lower(btrim(normalized_email))",
            name="normalized_email_canonical",
        ),
        CheckConstraint("length(password_hash) > 0", name="password_hash_not_empty"),
        CheckConstraint(
            "account_status IN ('PENDING_EMAIL','ACTIVE','SUSPENDED','LOCKED','DEACTIVATED')",
            name="account_status_valid",
        ),
        CheckConstraint(
            "(account_status = 'PENDING_EMAIL' AND email_verified_at IS NULL) OR "
            "(account_status IN ('ACTIVE','SUSPENDED','LOCKED','DEACTIVATED') "
            "AND email_verified_at IS NOT NULL)",
            name="email_verified_status",
        ),
        CheckConstraint("credential_version >= 1", name="credential_version_positive"),
        Index(
            "uq_users_active_normalized_email",
            "normalized_email",
            unique=True,
            postgresql_where=text("account_status <> 'DEACTIVATED'"),
        ),
    )


class UserSession(Base):
    """Web cookie-only user session (`mmm.user_sessions`; UDR-006)."""

    __tablename__ = "user_sessions"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    secret_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    credential_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )
    idle_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("clock_timestamp() + interval '12 hours'"),
    )
    absolute_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("clock_timestamp() + interval '7 days'"),
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint("secret_hash", name="uq_user_sessions_secret_hash"),
        CheckConstraint("octet_length(secret_hash) = 32", name="secret_hash_len_32"),
        CheckConstraint("credential_version >= 1", name="credential_version_positive"),
        CheckConstraint("idle_expires_at <= absolute_expires_at", name="idle_lte_absolute"),
        CheckConstraint("absolute_expires_at > created_at", name="absolute_gt_created"),
        Index(
            "ix_user_sessions_user_live",
            "user_id",
            "absolute_expires_at",
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )


class EmailVerificationChallenge(Base):
    """Single-use email verification challenge digest (`mmm.email_verification_challenges`)."""

    __tablename__ = "email_verification_challenges"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("clock_timestamp() + interval '24 hours'"),
    )
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_email_verif_token_hash"),
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_len_32"),
        CheckConstraint("expires_at > created_at", name="expires_gt_created"),
        CheckConstraint(
            "NOT (consumed_at IS NOT NULL AND revoked_at IS NOT NULL)",
            name="not_consumed_and_revoked",
        ),
        Index(
            "ix_email_verif_user_live",
            "user_id",
            "expires_at",
            postgresql_where=text("consumed_at IS NULL AND revoked_at IS NULL"),
        ),
    )


class PasswordResetChallenge(Base):
    """Single-use password reset challenge digest (`mmm.password_reset_challenges`)."""

    __tablename__ = "password_reset_challenges"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("clock_timestamp() + interval '30 minutes'"),
    )
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_pw_reset_token_hash"),
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_len_32"),
        CheckConstraint("expires_at > created_at", name="expires_gt_created"),
        CheckConstraint(
            "NOT (consumed_at IS NOT NULL AND revoked_at IS NOT NULL)",
            name="not_consumed_and_revoked",
        ),
        Index(
            "ix_pw_reset_user_live",
            "user_id",
            "expires_at",
            postgresql_where=text("consumed_at IS NULL AND revoked_at IS NULL"),
        ),
    )


class EmailOtpChallenge(Base):
    """Single-use 6-digit email verification OTP digest (`mmm.email_otp_challenges`)."""

    __tablename__ = "email_otp_challenges"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    purpose: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default=text("'EMAIL_VERIFICATION'"),
    )
    otp_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    attempt_count: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        server_default=text("0"),
    )
    max_attempts: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        server_default=text("5"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("clock_timestamp() + interval '10 minutes'"),
    )
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("purpose IN ('EMAIL_VERIFICATION')", name="purpose_valid"),
        CheckConstraint("octet_length(otp_hash) = 32", name="otp_hash_len_32"),
        CheckConstraint("max_attempts = 5", name="max_attempts_eq_5"),
        CheckConstraint(
            "attempt_count >= 0 AND attempt_count <= max_attempts",
            name="attempt_count_range",
        ),
        CheckConstraint("expires_at > created_at", name="expires_gt_created"),
        CheckConstraint(
            "NOT (consumed_at IS NOT NULL AND revoked_at IS NOT NULL)",
            name="not_consumed_and_revoked",
        ),
        Index(
            "ix_email_otp_user_live",
            "user_id",
            "expires_at",
            postgresql_where=text("consumed_at IS NULL AND revoked_at IS NULL"),
        ),
    )
