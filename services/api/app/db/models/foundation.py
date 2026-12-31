"""SQLAlchemy 2.x foundation models for workspaces, weddings, families & history (Rev 0002)."""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import (
    PG_BACKEND_PID,
    PG_CLOCK_TIMESTAMP,
    PG_CURRENT_XACT_ID,
    PG_GEN_RANDOM_UUID,
    XID8,
    Base,
)


class Workspace(Base):
    """Tenant root supporting multiple weddings (`mmm.workspaces`)."""

    __tablename__ = "workspaces"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    display_name: Mapped[str] = mapped_column(String(150), nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text("'ACTIVE'"),
    )
    current_owner_membership_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=True,
    )
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.users.id", ondelete="RESTRICT"),
        nullable=False,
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
            "lifecycle_status IN ('ACTIVE','INACTIVE')",
            name="lifecycle_status_valid",
        ),
        ForeignKeyConstraint(
            ["id", "current_owner_membership_id"],
            ["mmm.workspace_memberships.workspace_id", "mmm.workspace_memberships.id"],
            name="fk_workspaces_current_owner",
            ondelete="RESTRICT",
            deferrable=True,
            initially="DEFERRED",
            use_alter=True,
        ),
    )


class WorkspaceMembership(Base):
    """Workspace membership period (`mmm.workspace_memberships`; CFM-09)."""

    __tablename__ = "workspace_memberships"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.workspaces.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('ACTIVE','SUSPENDED','ENDED')",
            name="status_valid",
        ),
        CheckConstraint(
            "(status = 'ACTIVE' AND suspended_at IS NULL AND ended_at IS NULL) OR "
            "(status = 'SUSPENDED' AND suspended_at IS NOT NULL AND ended_at IS NULL) OR "
            "(status = 'ENDED' AND suspended_at IS NULL AND ended_at IS NOT NULL)",
            name="state_timestamps",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_ws_memberships_ws_id"),
        UniqueConstraint("workspace_id", "id", "user_id", name="uq_ws_memberships_ws_id_user"),
        Index(
            "uq_ws_memberships_open_period",
            "workspace_id",
            "user_id",
            unique=True,
            postgresql_where=text("status IN ('ACTIVE','SUSPENDED')"),
        ),
    )


class WorkspaceOwnershipHistory(Base):
    """Protected append-only workspace ownership history (`mmm.workspace_ownership_history`)."""

    __tablename__ = "workspace_ownership_history"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.workspaces.id", ondelete="RESTRICT"),
        nullable=False,
    )
    event_type: Mapped[str] = mapped_column(String(30), nullable=False)
    previous_membership_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=True,
    )
    previous_owner_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=True,
    )
    new_membership_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    new_owner_user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    actor_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )

    __table_args__ = (
        CheckConstraint(
            "event_type IN ('INITIAL_ASSIGNMENT','TRANSFER')",
            name="event_type_valid",
        ),
        CheckConstraint(
            "(event_type = 'INITIAL_ASSIGNMENT' "
            "AND previous_membership_id IS NULL AND previous_owner_user_id IS NULL) OR "
            "(event_type = 'TRANSFER' "
            "AND previous_membership_id IS NOT NULL AND previous_owner_user_id IS NOT NULL)",
            name="previous_tuple_consistent",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "previous_membership_id", "previous_owner_user_id"],
            [
                "mmm.workspace_memberships.workspace_id",
                "mmm.workspace_memberships.id",
                "mmm.workspace_memberships.user_id",
            ],
            name="fk_ws_owner_hist_prev_member",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "new_membership_id", "new_owner_user_id"],
            [
                "mmm.workspace_memberships.workspace_id",
                "mmm.workspace_memberships.id",
                "mmm.workspace_memberships.user_id",
            ],
            name="fk_ws_owner_hist_new_member",
            ondelete="RESTRICT",
        ),
    )


class WorkspaceMembershipEvent(Base):
    """Protected append-only workspace membership events (`mmm.workspace_membership_events`)."""

    __tablename__ = "workspace_membership_events"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    workspace_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    membership_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )

    __table_args__ = (
        CheckConstraint(
            "event_type IN ('CREATED','SUSPENDED','RESTORED','ENDED')",
            name="event_type_valid",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "membership_id", "user_id"],
            [
                "mmm.workspace_memberships.workspace_id",
                "mmm.workspace_memberships.id",
                "mmm.workspace_memberships.user_id",
            ],
            name="fk_ws_member_events_member",
            ondelete="RESTRICT",
        ),
    )


class Wedding(Base):
    """Wedding entity belonging to a workspace (`mmm.weddings`)."""

    __tablename__ = "weddings"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.workspaces.id", ondelete="RESTRICT"),
        nullable=False,
    )
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    bride_display_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    groom_display_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    wedding_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text("'ACTIVE'"),
    )
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.users.id", ondelete="RESTRICT"),
        nullable=False,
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
        CheckConstraint("btrim(timezone) <> ''", name="timezone_not_blank"),
        CheckConstraint(
            "lifecycle_status IN ('DRAFT','PLANNING','ACTIVE','COMPLETED','CANCELLED','ARCHIVED')",
            name="lifecycle_status_valid",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_weddings_workspace_id"),
        Index("ix_weddings_ws_status", "workspace_id", "lifecycle_status"),
    )


class WeddingSettings(Base):
    """Per-wedding configuration (`mmm.wedding_settings`)."""

    __tablename__ = "wedding_settings"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    wedding_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.weddings.id", ondelete="RESTRICT"),
        nullable=False,
    )
    default_language: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text("'en'"),
    )
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    guest_access_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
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

    __table_args__ = (UniqueConstraint("wedding_id", name="uq_wedding_settings_wedding_id"),)


class Family(Base):
    """BRIDE or GROOM family within a wedding (`mmm.families`; CFM-10)."""

    __tablename__ = "families"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    wedding_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.weddings.id", ondelete="RESTRICT"),
        nullable=False,
    )
    family_type: Mapped[str] = mapped_column(String(20), nullable=False)
    display_name: Mapped[str] = mapped_column(String(150), nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text("'ACTIVE'"),
    )
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.users.id", ondelete="RESTRICT"),
        nullable=False,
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
        CheckConstraint("family_type IN ('BRIDE','GROOM')", name="family_type_valid"),
        CheckConstraint("btrim(display_name) <> ''", name="display_name_not_blank"),
        CheckConstraint(
            "lifecycle_status IN ('ACTIVE','INACTIVE')",
            name="lifecycle_status_valid",
        ),
        UniqueConstraint("wedding_id", "id", name="uq_families_wedding_id"),
        Index(
            "uq_families_active_type",
            "wedding_id",
            "family_type",
            unique=True,
            postgresql_where=text("lifecycle_status = 'ACTIVE'"),
        ),
    )


class FamilyMembership(Base):
    """Exact workspace-membership-period family link (`mmm.family_memberships`; DFR-15/16)."""

    __tablename__ = "family_memberships"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    workspace_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    workspace_membership_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    wedding_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    family_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )

    __table_args__ = (
        CheckConstraint("status IN ('ACTIVE','ENDED')", name="status_valid"),
        CheckConstraint(
            "(status = 'ACTIVE' AND ended_at IS NULL) OR "
            "(status = 'ENDED' AND ended_at IS NOT NULL)",
            name="state_timestamps",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "workspace_membership_id", "user_id"],
            [
                "mmm.workspace_memberships.workspace_id",
                "mmm.workspace_memberships.id",
                "mmm.workspace_memberships.user_id",
            ],
            name="fk_family_memberships_ws_member",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "wedding_id"],
            ["mmm.weddings.workspace_id", "mmm.weddings.id"],
            name="fk_family_memberships_wedding",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["wedding_id", "family_id"],
            ["mmm.families.wedding_id", "mmm.families.id"],
            name="fk_family_memberships_family",
            ondelete="RESTRICT",
        ),
        Index(
            "uq_family_memberships_active_period",
            "family_id",
            "workspace_membership_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )


class FamilyMembershipEvent(Base):
    """Protected append-only family membership events (`mmm.family_membership_events`)."""

    __tablename__ = "family_membership_events"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    workspace_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    family_membership_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "mmm.family_memberships.id",
            name="fk_family_member_events_fm",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    cause: Mapped[str] = mapped_column(String(40), nullable=False)
    actor_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )

    __table_args__ = (
        CheckConstraint("event_type IN ('CREATED','ENDED')", name="event_type_valid"),
        CheckConstraint("cause IN ('DIRECT_ADD','DIRECT_END')", name="cause_valid"),
    )


class FamilyLifecycleHistory(Base):
    """Protected append-only family lifecycle history (`mmm.family_lifecycle_history`)."""

    __tablename__ = "family_lifecycle_history"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    wedding_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    family_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )

    __table_args__ = (
        CheckConstraint(
            "event_type IN ('CREATED','DEACTIVATED','REACTIVATED')",
            name="event_type_valid",
        ),
        ForeignKeyConstraint(
            ["wedding_id", "family_id"],
            ["mmm.families.wedding_id", "mmm.families.id"],
            name="fk_family_lifecycle_hist_family",
            ondelete="RESTRICT",
        ),
    )


class OperationContext(Base):
    """Ephemeral tx-local operation context (`mmm.operation_contexts`; no FK on workspace_id)."""

    __tablename__ = "operation_contexts"

    context_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=PG_GEN_RANDOM_UUID,
    )
    transaction_id: Mapped[str] = mapped_column(
        XID8(),
        nullable=False,
        server_default=PG_CURRENT_XACT_ID,
    )
    backend_pid: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=PG_BACKEND_PID,
    )
    actor_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("mmm.users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    operation_code: Mapped[str] = mapped_column(String(80), nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    target_type: Mapped[str] = mapped_column(String(40), nullable=False)
    target_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    request_fingerprint: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=PG_CLOCK_TIMESTAMP,
    )

    __table_args__ = (
        CheckConstraint(
            "request_fingerprint IS NULL OR octet_length(request_fingerprint) = 32",
            name="request_fingerprint_len_32",
        ),
        UniqueConstraint("transaction_id", "backend_pid", name="uq_op_ctx_tx_pid"),
    )
