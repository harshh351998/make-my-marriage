"""Explicit SQLAlchemy model registration for Alembic metadata discovery."""

from app.db.models.foundation import (
    Family,
    FamilyLifecycleHistory,
    FamilyMembership,
    FamilyMembershipEvent,
    OperationContext,
    Wedding,
    WeddingSettings,
    Workspace,
    WorkspaceMembership,
    WorkspaceMembershipEvent,
    WorkspaceOwnershipHistory,
)
from app.db.models.identity import (
    EmailOtpChallenge,
    EmailVerificationChallenge,
    PasswordResetChallenge,
    User,
    UserSession,
)

__all__ = [
    "EmailOtpChallenge",
    "EmailVerificationChallenge",
    "Family",
    "FamilyLifecycleHistory",
    "FamilyMembership",
    "FamilyMembershipEvent",
    "OperationContext",
    "PasswordResetChallenge",
    "User",
    "UserSession",
    "Wedding",
    "WeddingSettings",
    "Workspace",
    "WorkspaceMembership",
    "WorkspaceMembershipEvent",
    "WorkspaceOwnershipHistory",
]
