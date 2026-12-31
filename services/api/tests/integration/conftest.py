"""Disposable PostgreSQL 18.7 fixture for M1 foundation integration tests.

Requires explicit opt-in environment variables (never uses make_my_marriage_dev
and never embeds an admin password in a URL string):
- MMM_TEST_ADMIN_HOST: loopback host for PG 18.7 (e.g. 127.0.0.1)
- MMM_TEST_ADMIN_PORT: must be explicitly set to 5434 (5432/5433 rejected)
- MMM_TEST_ADMIN_USER: PG 18 admin/bootstrap login (e.g. postgres)
- MMM_TEST_ADMIN_PASSWORD: PG 18 admin/bootstrap password
- MMM_TEST_MIGRATOR_PASSWORD: password for mmm_migrator
- MMM_TEST_APP_PASSWORD: password for mmm_app
- MMM_TEST_AUTH_APP_PASSWORD: password for mmm_auth_app

Tests skip cleanly when admin connection settings are not provided.

IMPORTANT: PostgreSQL role memberships (pg_auth_members) are CLUSTER-GLOBAL.
While the test fixture runs Alembic upgrade(), temporary SET ROLE edges are
active cluster-wide until revoked in the finally block and independently
verified. A SIGKILL/power loss can skip finally blocks; always verify zero
leftover mmm_* edges in pg_auth_members after any abnormal termination.
"""

import os
import re
import secrets
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import URL, Connection, Engine, create_engine, text

from alembic import command

API_DIR = Path(__file__).resolve().parents[2]
EXPECTED_PORT = 5434
_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost"})
_FORBIDDEN_PORTS = frozenset({5432, 5433})
_FORBIDDEN_DBS = frozenset({"make_my_marriage_dev", "postgres", "template0", "template1"})
_TEST_DB_RE = re.compile(r"^make_my_marriage_test_[a-z0-9_]+$")
_FUNCTION_OWNERS = ("mmm_auth_executor", "mmm_operation_executor", "mmm_history_writer")
_BASELINE_MMM_USAGE_ROLES = (
    "mmm_app",
    "mmm_auth_app",
    "mmm_operation_executor",
    "mmm_auth_executor",
    "mmm_history_writer",
)
_NON_OWNER_MMM_ROLES = ("mmm_migrator", *_BASELINE_MMM_USAGE_ROLES)
_REQUIRED_TEST_ENV_VARS = (
    "MMM_TEST_ADMIN_HOST",
    "MMM_TEST_ADMIN_PORT",
    "MMM_TEST_ADMIN_USER",
    "MMM_TEST_ADMIN_PASSWORD",
    "MMM_TEST_MIGRATOR_PASSWORD",
    "MMM_TEST_APP_PASSWORD",
    "MMM_TEST_AUTH_APP_PASSWORD",
)


@dataclass(frozen=True)
class AdminTargetConfig:
    host: str
    port: int
    user: str
    password: str


@dataclass(frozen=True)
class DisposableDB:
    db_name: str
    run_id: str
    port: int
    admin_engine: Engine
    migrator_engine: Engine
    app_engine: Engine
    auth_engine: Engine


def validate_test_admin_config(
    *,
    host: str | None,
    port_raw: str | None,
    user: str | None,
    password: str | None,
) -> AdminTargetConfig:
    """Validate separate admin connection variables before any connection attempt."""
    clean_host = (host or "").strip()
    if clean_host not in _ALLOWED_HOSTS:
        raise RuntimeError(
            f"Refusing test run on non-loopback host {clean_host!r}; "
            "expected '127.0.0.1' (or 'localhost')"
        )
    if port_raw is None or not port_raw.strip():
        raise RuntimeError(
            "MMM_TEST_ADMIN_PORT must be explicitly set to 5434 (missing port rejected)"
        )
    try:
        port = int(port_raw.strip())
    except ValueError as exc:
        raise RuntimeError(f"Invalid MMM_TEST_ADMIN_PORT value: {port_raw!r}") from exc
    if port in _FORBIDDEN_PORTS:
        raise RuntimeError(f"Refusing test run on forbidden port {port} (PG 14/19 protection)")
    if port != EXPECTED_PORT:
        raise RuntimeError(f"Refusing test run on unexpected port {port}; expected {EXPECTED_PORT}")
    clean_user = (user or "").strip()
    if not clean_user:
        raise RuntimeError("MMM_TEST_ADMIN_USER must not be empty")
    if not password:
        raise RuntimeError("MMM_TEST_ADMIN_PASSWORD must not be empty")
    return AdminTargetConfig(host=clean_host, port=port, user=clean_user, password=password)


def _build_role_url(host: str, port: int, db_name: str, username: str, password: str) -> URL:
    return URL.create(
        drivername="postgresql+psycopg",
        username=username,
        password=password,
        host=host,
        port=port,
        database=db_name,
    )


def _query_mmm_role_edges(conn: Connection) -> list[tuple[str, str]]:
    rows = conn.execute(
        text(
            "SELECT r.rolname, m.rolname FROM pg_auth_members am "
            "JOIN pg_roles r ON r.oid = am.roleid "
            "JOIN pg_roles m ON m.oid = am.member "
            "WHERE r.rolname LIKE 'mmm\\_%' ESCAPE '\\' "
            "OR m.rolname LIKE 'mmm\\_%' ESCAPE '\\' "
            "ORDER BY r.rolname, m.rolname"
        )
    ).all()
    return [(str(r), str(m)) for r, m in rows]


def _query_schema_acl_snapshot(
    conn: Connection,
) -> tuple[
    list[tuple[str, str, str]],
    list[tuple[str, str, str]],
    list[str],
    list[str],
]:
    """Inspect pg_namespace.nspacl on mmm and public before dropping the test DB.

    Returns (unexpected_create, unexpected_usage, actual_baseline_usage, missing_baseline_usage).
    Expected baseline:
      - mmm: mmm_schema_owner owns schema (USAGE+CREATE); the exact 5 runtime/executor
        roles (mmm_app, mmm_auth_app, mmm_operation_executor, mmm_auth_executor,
        mmm_history_writer) hold USAGE only; mmm_migrator and PUBLIC hold neither.
      - public: PUBLIC and all 6 non-owner mmm_* roles hold neither USAGE nor CREATE.
    """
    rows = conn.execute(
        text(
            "SELECT n.nspname, "
            "CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END AS grantee, "
            "a.privilege_type, "
            "(a.grantee = n.nspowner) AS is_owner "
            "FROM pg_namespace n, "
            "aclexplode(COALESCE(n.nspacl, acldefault('n', n.nspowner))) a "
            "WHERE n.nspname IN ('mmm', 'public') "
            "ORDER BY 1, 2, 3"
        )
    ).all()
    unexpected_create: list[tuple[str, str, str]] = []
    unexpected_usage: list[tuple[str, str, str]] = []
    actual_baseline_usage: set[str] = set()
    checked_grantees = {"PUBLIC", *_NON_OWNER_MMM_ROLES}

    for schema_name, grantee, priv, is_owner in rows:
        schema = str(schema_name)
        who = str(grantee)
        privilege = str(priv)
        if bool(is_owner):
            continue
        if privilege == "CREATE" and (schema == "mmm" or who in checked_grantees):
            unexpected_create.append((schema, who, privilege))
        elif privilege == "USAGE":
            if schema == "mmm" and who in _BASELINE_MMM_USAGE_ROLES:
                actual_baseline_usage.add(who)
            elif schema == "mmm" or who in checked_grantees:
                unexpected_usage.append((schema, who, privilege))

    actual_sorted = sorted(actual_baseline_usage)
    missing_sorted = sorted(set(_BASELINE_MMM_USAGE_ROLES) - actual_baseline_usage)
    return unexpected_create, unexpected_usage, actual_sorted, missing_sorted


def _write_schema_evidence(
    *,
    db_name: str,
    run_id: str,
    status: str,
    db_preserved: bool,
    edges: list[tuple[str, str]],
    unexpected_create: list[tuple[str, str, str]],
    unexpected_usage: list[tuple[str, str, str]],
    baseline_usage: list[str],
    missing_usage: list[str],
    note: str = "",
) -> None:
    evidence_path = os.environ.get("MMM_TEST_SCHEMA_EVIDENCE_PATH")
    if not evidence_path:
        return
    expected_sorted = sorted(_BASELINE_MMM_USAGE_ROLES)
    lines = [
        f"DISPOSABLE_DB={db_name}",
        f"RUN_ID={run_id}",
        f"BEFORE_DROP_SCHEMA_CHECK={status}",
        f"DB_PRESERVED_FOR_INSPECTION={'TRUE' if db_preserved else 'FALSE'}",
        f"EXPECTED_BASELINE_MMM_USAGE_ROLES={','.join(expected_sorted)}",
        f"ACTUAL_BASELINE_MMM_USAGE_ROLES={','.join(baseline_usage)}",
        f"MISSING_BASELINE_MMM_USAGE_ROLES={','.join(missing_usage)}",
        f"UNEXPECTED_SCHEMA_CREATE={unexpected_create!r}",
        f"UNEXPECTED_SCHEMA_USAGE={unexpected_usage!r}",
        f"RESIDUAL_MMM_ROLE_EDGES={edges!r}",
    ]
    if note:
        lines.append(f"NOTE={note}")
    Path(evidence_path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _verify_migration_window_revoked(
    conn: Connection,
    *,
    db_name: str,
    run_id: str = "",
    record_evidence: bool = False,
) -> None:
    leftover_edges = _query_mmm_role_edges(conn)
    unexpected_create, unexpected_usage, actual_usage, missing_usage = _query_schema_acl_snapshot(
        conn
    )
    expected_usage = sorted(_BASELINE_MMM_USAGE_ROLES)
    ok = not leftover_edges and not unexpected_create and not unexpected_usage and not missing_usage
    if record_evidence:
        _write_schema_evidence(
            db_name=db_name,
            run_id=run_id,
            status="PASS" if ok else "FAIL",
            db_preserved=not ok,
            edges=leftover_edges,
            unexpected_create=unexpected_create,
            unexpected_usage=unexpected_usage,
            baseline_usage=actual_usage,
            missing_usage=missing_usage,
        )
    if leftover_edges:
        raise RuntimeError(
            f"Temporary role edges were NOT fully revoked on {db_name!r} (run_id={run_id!r}): "
            f"{leftover_edges!r}. Disposable DB preserved; manual cleanup required."
        )
    if unexpected_create:
        raise RuntimeError(
            f"Unexpected schema CREATE grant(s) remain on {db_name!r} (run_id={run_id!r}): "
            f"{unexpected_create!r}. Disposable DB preserved; manual cleanup required."
        )
    if unexpected_usage:
        raise RuntimeError(
            f"Unexpected schema USAGE grant(s) remain on {db_name!r} (run_id={run_id!r}): "
            f"{unexpected_usage!r} (expected baseline={expected_usage!r}, "
            f"actual={actual_usage!r}). Disposable DB preserved; manual cleanup required."
        )
    if missing_usage:
        raise RuntimeError(
            f"Missing baseline USAGE grant(s) on schema mmm in {db_name!r} (run_id={run_id!r}): "
            f"missing={missing_usage!r}, expected={expected_usage!r}, actual={actual_usage!r}. "
            "Disposable DB preserved; manual cleanup required."
        )


def _finalize_disposable_db(
    *,
    admin_cfg: AdminTargetConfig,
    db_name: str,
    run_id: str,
    db_created: bool,
    comment_written: bool,
    db_admin_engine: Engine | None,
    migrator_engine: Engine | None,
    app_engine: Engine | None,
    auth_engine: Engine | None,
) -> None:
    """Verify pre-drop invariants and drop the disposable DB ONLY if verification passes."""
    pre_drop_verified = False
    pre_drop_error: Exception | None = None

    for eng in (auth_engine, app_engine, migrator_engine):
        if eng is not None:
            eng.dispose()

    if db_admin_engine is not None:
        try:
            with db_admin_engine.connect() as conn:
                _verify_migration_window_revoked(
                    conn,
                    db_name=db_name,
                    run_id=run_id,
                    record_evidence=True,
                )
            pre_drop_verified = True
        except Exception as exc:
            pre_drop_error = exc
            evidence_path = os.environ.get("MMM_TEST_SCHEMA_EVIDENCE_PATH")
            if evidence_path and not Path(evidence_path).exists():
                _write_schema_evidence(
                    db_name=db_name,
                    run_id=run_id,
                    status="FAIL",
                    db_preserved=db_created,
                    edges=[],
                    unexpected_create=[],
                    unexpected_usage=[],
                    baseline_usage=[],
                    missing_usage=sorted(_BASELINE_MMM_USAGE_ROLES),
                    note=f"pre-drop verification error: {type(exc).__name__}: {exc}",
                )
        finally:
            db_admin_engine.dispose()
    elif db_created:
        pre_drop_error = RuntimeError(
            f"Pre-drop verification could not run on {db_name!r} (run_id={run_id!r}) because "
            "db_admin_engine was not initialized. Disposable DB preserved for inspection."
        )
        _write_schema_evidence(
            db_name=db_name,
            run_id=run_id,
            status="FAIL",
            db_preserved=True,
            edges=[],
            unexpected_create=[],
            unexpected_usage=[],
            baseline_usage=[],
            missing_usage=sorted(_BASELINE_MMM_USAGE_ROLES),
            note=str(pre_drop_error),
        )

    # Automatic DROP DATABASE is permitted ONLY after successful pre-drop verification.
    if db_created and pre_drop_verified and pre_drop_error is None:
        _drop_disposable_db(
            admin_cfg,
            db_name=db_name,
            run_id=run_id,
            comment_written=comment_written,
        )
    elif pre_drop_error is not None:
        raise RuntimeError(
            f"Pre-drop verification failed for disposable DB {db_name!r} "
            f"(run_id={run_id!r}); database was PRESERVED (not dropped). "
            f"Detail: {pre_drop_error}"
        ) from pre_drop_error


def _revoke_recorded_window(
    conn: Connection,
    *,
    db_name: str,
    run_id: str = "",
    granted_schema_create: list[str],
    granted_edges: list[tuple[str, str]],
) -> None:
    errors: list[Exception] = []
    for owner in reversed(granted_schema_create):
        try:
            conn.execute(text(f"REVOKE CREATE ON SCHEMA mmm FROM {owner}"))
        except Exception as exc:  # pragma: no cover - best-effort cleanup on failure
            errors.append(exc)
    for role, member in reversed(granted_edges):
        try:
            conn.execute(text(f"REVOKE {role} FROM {member}"))
        except Exception as exc:  # pragma: no cover - best-effort cleanup on failure
            errors.append(exc)
    _verify_migration_window_revoked(
        conn,
        db_name=db_name,
        run_id=run_id,
        record_evidence=False,
    )
    if errors:
        raise RuntimeError(f"Errors occurred while revoking temporary grants: {errors!r}")


def _grant_and_run_migration(
    db_admin_conn: Connection,
    *,
    admin_cfg: AdminTargetConfig,
    db_name: str,
    run_id: str,
    migrator_pw: str,
    target_revision: str = "0002_ws_wedding_family",
    action: str = "upgrade",
) -> None:
    existing_edges = _query_mmm_role_edges(db_admin_conn)
    if existing_edges:
        raise RuntimeError(
            f"Refusing to open test migration window: existing cluster-global mmm_* role "
            f"edges detected: {existing_edges!r}"
        )

    granted_edges: list[tuple[str, str]] = []
    granted_schema_create: list[str] = []
    old_env = {
        k: os.environ.get(k)
        for k in (
            "MMM_MIGRATION_DB_HOST",
            "MMM_MIGRATION_DB_PORT",
            "MMM_MIGRATION_DB_NAME",
            "MMM_MIGRATION_DB_USER",
            "MMM_MIGRATION_DB_PASSWORD",
        )
    }

    try:
        db_admin_conn.execute(
            text("GRANT mmm_schema_owner TO mmm_migrator WITH SET TRUE, INHERIT FALSE, ADMIN FALSE")
        )
        granted_edges.append(("mmm_schema_owner", "mmm_migrator"))
        for owner in _FUNCTION_OWNERS:
            db_admin_conn.execute(
                text(f"GRANT {owner} TO mmm_schema_owner WITH SET TRUE, INHERIT FALSE, ADMIN FALSE")
            )
            granted_edges.append((owner, "mmm_schema_owner"))
            db_admin_conn.execute(text(f"GRANT CREATE ON SCHEMA mmm TO {owner}"))
            granted_schema_create.append(owner)

        os.environ["MMM_MIGRATION_DB_HOST"] = admin_cfg.host
        os.environ["MMM_MIGRATION_DB_PORT"] = str(admin_cfg.port)
        os.environ["MMM_MIGRATION_DB_NAME"] = db_name
        os.environ["MMM_MIGRATION_DB_USER"] = "mmm_migrator"
        os.environ["MMM_MIGRATION_DB_PASSWORD"] = migrator_pw

        from app.core.migration_config import get_migration_settings

        get_migration_settings.cache_clear()
        cfg = Config(str(API_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(API_DIR / "alembic"))
        if action == "upgrade":
            command.upgrade(cfg, target_revision)
        elif action == "downgrade":
            command.downgrade(cfg, target_revision)
        else:
            raise ValueError(f"Unsupported Alembic action: {action!r}")
    finally:
        from app.core.migration_config import get_migration_settings

        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_migration_settings.cache_clear()
        # Reverse-revoke even if GRANT failed partway or Alembic raised.
        _revoke_recorded_window(
            db_admin_conn,
            db_name=db_name,
            run_id=run_id,
            granted_schema_create=granted_schema_create,
            granted_edges=granted_edges,
        )


def _drop_disposable_db(
    admin_cfg: AdminTargetConfig,
    *,
    db_name: str,
    run_id: str,
    comment_written: bool,
) -> None:
    if db_name == "make_my_marriage_dev" or not _TEST_DB_RE.match(db_name):
        raise RuntimeError(f"Refusing to drop unexpected database name: {db_name!r}")

    drop_engine = create_engine(
        _build_role_url(
            admin_cfg.host, admin_cfg.port, "postgres", admin_cfg.user, admin_cfg.password
        ),
        isolation_level="AUTOCOMMIT",
    )
    try:
        with drop_engine.connect() as conn:
            comment = conn.execute(
                text(
                    "SELECT shobj_description(oid, 'pg_database') "
                    "FROM pg_database WHERE datname = :db"
                ),
                {"db": db_name},
            ).scalar_one_or_none()
            if comment_written and comment != f"mmm_test_run:{run_id}":
                raise RuntimeError(
                    f"Refusing to drop {db_name!r}: COMMENT marker mismatch ({comment!r})"
                )
            if not comment_written and comment is not None:
                raise RuntimeError(
                    f"Refusing to drop {db_name!r}: unexpected COMMENT marker ({comment!r})"
                )
            conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :db AND pid <> pg_backend_pid()"
                ),
                {"db": db_name},
            )
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
    finally:
        drop_engine.dispose()


def _provision_disposable_db(*, target_revision: str) -> Generator[DisposableDB, None, None]:
    if not any(os.environ.get(name) for name in _REQUIRED_TEST_ENV_VARS):
        pytest.skip("Set MMM_TEST_ADMIN_* and MMM_TEST_*_PASSWORD vars to run live DB tests")

    missing = [name for name in _REQUIRED_TEST_ENV_VARS if not os.environ.get(name)]
    if missing:
        raise RuntimeError(
            f"Incomplete disposable test configuration; missing: {', '.join(missing)}"
        )

    admin_cfg = validate_test_admin_config(
        host=os.environ.get("MMM_TEST_ADMIN_HOST"),
        port_raw=os.environ.get("MMM_TEST_ADMIN_PORT"),
        user=os.environ.get("MMM_TEST_ADMIN_USER"),
        password=os.environ.get("MMM_TEST_ADMIN_PASSWORD"),
    )
    migrator_pw = os.environ["MMM_TEST_MIGRATOR_PASSWORD"]
    app_pw = os.environ["MMM_TEST_APP_PASSWORD"]
    auth_pw = os.environ["MMM_TEST_AUTH_APP_PASSWORD"]

    run_id = secrets.token_hex(6)
    db_name = f"make_my_marriage_test_{run_id}"
    assert _TEST_DB_RE.match(db_name) and db_name not in _FORBIDDEN_DBS

    db_created = False
    comment_written = False
    db_admin_engine: Engine | None = None
    migrator_engine: Engine | None = None
    app_engine: Engine | None = None
    auth_engine: Engine | None = None

    bootstrap_engine = create_engine(
        _build_role_url(
            admin_cfg.host, admin_cfg.port, "postgres", admin_cfg.user, admin_cfg.password
        ),
        isolation_level="AUTOCOMMIT",
    )
    try:
        try:
            with bootstrap_engine.connect() as conn:
                ver, port = conn.execute(text("SELECT version(), inet_server_port()")).one()
                if "PostgreSQL 18." not in str(ver):
                    raise RuntimeError(f"Expected PG 18.x, got {ver!r}")
                if port != EXPECTED_PORT:
                    raise RuntimeError(f"Expected port {EXPECTED_PORT}, got {port!r}")
                existing = _query_mmm_role_edges(conn)
                if existing:
                    raise RuntimeError(
                        f"Cluster already has active mmm_* role edges: {existing!r}. "
                        "Clean up before running disposable tests."
                    )
                conn.execute(text(f'CREATE DATABASE "{db_name}" OWNER mmm_schema_owner'))
                db_created = True
                conn.execute(text(f"COMMENT ON DATABASE \"{db_name}\" IS 'mmm_test_run:{run_id}'"))
                comment_written = True
                conn.execute(
                    text(f'REVOKE CONNECT, TEMPORARY, CREATE ON DATABASE "{db_name}" FROM PUBLIC')
                )
                conn.execute(
                    text(
                        f'GRANT CONNECT ON DATABASE "{db_name}" '
                        "TO mmm_migrator, mmm_app, mmm_auth_app"
                    )
                )
        finally:
            bootstrap_engine.dispose()

        db_admin_engine = create_engine(
            _build_role_url(
                admin_cfg.host, admin_cfg.port, db_name, admin_cfg.user, admin_cfg.password
            ),
            isolation_level="AUTOCOMMIT",
        )
        migrator_engine = create_engine(
            _build_role_url(admin_cfg.host, admin_cfg.port, db_name, "mmm_migrator", migrator_pw)
        )
        app_engine = create_engine(
            _build_role_url(admin_cfg.host, admin_cfg.port, db_name, "mmm_app", app_pw)
        )
        auth_engine = create_engine(
            _build_role_url(admin_cfg.host, admin_cfg.port, db_name, "mmm_auth_app", auth_pw)
        )

        with db_admin_engine.connect() as conn:
            cur_db, comment = conn.execute(
                text(
                    "SELECT current_database(), shobj_description(oid, 'pg_database') "
                    "FROM pg_database WHERE datname = current_database()"
                )
            ).one()
            if cur_db != db_name or cur_db == "make_my_marriage_dev":
                raise RuntimeError(f"Unexpected current_database(): {cur_db!r}")
            if comment != f"mmm_test_run:{run_id}":
                raise RuntimeError(f"Unexpected database COMMENT marker: {comment!r}")

            conn.execute(text("REVOKE ALL ON SCHEMA public FROM PUBLIC"))
            conn.execute(text("CREATE SCHEMA mmm AUTHORIZATION mmm_schema_owner"))
            conn.execute(text("REVOKE ALL ON SCHEMA mmm FROM PUBLIC"))
            conn.execute(
                text(
                    "GRANT USAGE ON SCHEMA mmm TO "
                    "mmm_app, mmm_auth_app, mmm_operation_executor, "
                    "mmm_auth_executor, mmm_history_writer"
                )
            )
            _grant_and_run_migration(
                conn,
                admin_cfg=admin_cfg,
                db_name=db_name,
                run_id=run_id,
                migrator_pw=migrator_pw,
                target_revision=target_revision,
            )

        yield DisposableDB(
            db_name=db_name,
            run_id=run_id,
            port=admin_cfg.port,
            admin_engine=db_admin_engine,
            migrator_engine=migrator_engine,
            app_engine=app_engine,
            auth_engine=auth_engine,
        )
    finally:
        _finalize_disposable_db(
            admin_cfg=admin_cfg,
            db_name=db_name,
            run_id=run_id,
            db_created=db_created,
            comment_written=comment_written,
            db_admin_engine=db_admin_engine,
            migrator_engine=migrator_engine,
            app_engine=app_engine,
            auth_engine=auth_engine,
        )


@pytest.fixture(scope="module")
def disposable_db() -> Generator[DisposableDB, None, None]:
    """Frozen M1 foundation fixture pinned to revision 0002_ws_wedding_family."""
    yield from _provision_disposable_db(target_revision="0002_ws_wedding_family")


@pytest.fixture(scope="module")
def disposable_otp_db() -> Generator[DisposableDB, None, None]:
    """Dedicated F1.2.1 email OTP fixture pinned to revision 0002a_email_otp."""
    yield from _provision_disposable_db(target_revision="0002a_email_otp")


@pytest.fixture(scope="module")
def disposable_0002b_db() -> Generator[DisposableDB, None, None]:
    """Dedicated Round 3 hardening fixture pinned to revision 0002b_harden_auth_locks_acls."""
    yield from _provision_disposable_db(target_revision="0002b_harden_auth_locks_acls")
