"""Safety guards preventing Alembic migrations against wrong clusters or roles."""

import re

from sqlalchemy import Connection, text

EXPECTED_PG_MAJOR = 18
EXPECTED_SESSION_USER = "mmm_migrator"
EXPECTED_SCHEMA_OWNER = "mmm_schema_owner"
FORBIDDEN_PORTS = frozenset({5432, 5433})
_ALLOWED_DB_NAME_RE = re.compile(r"^(make_my_marriage_dev|make_my_marriage_test_[a-z0-9_]+)$")
_PG_VERSION_RE = re.compile(r"\bPostgreSQL\s+(\d+)\.")


def validate_migration_target_config(
    *,
    db_name: str,
    db_port: int,
    db_user: str | None,
) -> None:
    """Validate target database, port, and login role before connecting."""
    if db_port in FORBIDDEN_PORTS:
        raise RuntimeError(
            f"Refusing migration on port {db_port}: "
            "PostgreSQL 14 (5432) and 19 (5433) are forbidden"
        )
    if not _ALLOWED_DB_NAME_RE.match(db_name):
        raise RuntimeError(
            f"Refusing migration on unexpected database {db_name!r}; "
            "expected 'make_my_marriage_dev' or 'make_my_marriage_test_<run_id>'"
        )
    if db_user != EXPECTED_SESSION_USER:
        raise RuntimeError(
            f"Refusing migration with login role {db_user!r}; expected {EXPECTED_SESSION_USER!r}"
        )


def verify_migration_version_string(version: str) -> None:
    """Require PostgreSQL 18.x server version."""
    match = _PG_VERSION_RE.search(version)
    if match is None or int(match.group(1)) != EXPECTED_PG_MAJOR:
        raise RuntimeError(
            f"Refusing migration on unsupported PostgreSQL server version: {version!r}"
        )


def verify_and_assume_schema_owner(
    connection: Connection,
    *,
    expected_db_name: str,
    expected_port: int,
) -> None:
    """Verify cluster/database/role identity and switch to `mmm_schema_owner`."""
    row = connection.execute(
        text("SELECT version(), inet_server_port(), current_database(), session_user, current_user")
    ).one()
    server_version, server_port, current_db, session_user, current_user = row

    verify_migration_version_string(str(server_version))

    if server_port in FORBIDDEN_PORTS:
        raise RuntimeError(
            f"Refusing migration on forbidden server port {server_port} (PG 14/19 protection)"
        )
    if server_port != expected_port:
        raise RuntimeError(
            f"Connected server port {server_port} does not match expected port {expected_port}"
        )
    if current_db != expected_db_name or not _ALLOWED_DB_NAME_RE.match(str(current_db)):
        raise RuntimeError(
            f"Connected database {current_db!r} does not match expected {expected_db_name!r}"
        )
    if session_user != EXPECTED_SESSION_USER:
        raise RuntimeError(
            f"Unexpected session_user {session_user!r}; expected {EXPECTED_SESSION_USER!r}"
        )
    if current_user not in {EXPECTED_SESSION_USER, EXPECTED_SCHEMA_OWNER}:
        raise RuntimeError(
            f"Unexpected initial current_user {current_user!r}; "
            f"expected {EXPECTED_SESSION_USER!r} or {EXPECTED_SCHEMA_OWNER!r}"
        )

    connection.execute(text(f"SET ROLE {EXPECTED_SCHEMA_OWNER}"))

    post_session_user, post_current_user = connection.execute(
        text("SELECT session_user, current_user")
    ).one()
    if post_session_user != EXPECTED_SESSION_USER:
        raise RuntimeError(
            f"session_user changed unexpectedly to {post_session_user!r} after SET ROLE"
        )
    if post_current_user != EXPECTED_SCHEMA_OWNER:
        raise RuntimeError(
            f"Failed to assume {EXPECTED_SCHEMA_OWNER!r}; current_user is {post_current_user!r}"
        )
