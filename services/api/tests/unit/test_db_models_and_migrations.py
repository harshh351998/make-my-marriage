"""Unit tests for SQLAlchemy foundation metadata, Alembic guards, and migration sources."""

import os
from pathlib import Path
from unittest.mock import Mock

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect

from app.core.migration_guard import (
    validate_migration_target_config,
    verify_and_assume_schema_owner,
    verify_migration_version_string,
)
from app.db import models as _models  # noqa: F401
from app.db.base import MMM_SCHEMA, Base

API_DIR = Path(__file__).resolve().parents[2]
VERSIONS_DIR = API_DIR / "alembic" / "versions"

EXPECTED_TABLES = frozenset(
    {
        "mmm.users",
        "mmm.user_sessions",
        "mmm.email_verification_challenges",
        "mmm.email_otp_challenges",
        "mmm.password_reset_challenges",
        "mmm.workspaces",
        "mmm.workspace_memberships",
        "mmm.workspace_ownership_history",
        "mmm.workspace_membership_events",
        "mmm.weddings",
        "mmm.wedding_settings",
        "mmm.families",
        "mmm.family_memberships",
        "mmm.family_membership_events",
        "mmm.family_lifecycle_history",
        "mmm.operation_contexts",
    }
)


def test_metadata_contains_exact_16_foundation_and_otp_tables_in_mmm_schema() -> None:
    assert set(Base.metadata.tables.keys()) == EXPECTED_TABLES
    for table in Base.metadata.tables.values():
        assert table.schema == MMM_SCHEMA


def test_key_foundation_constraints_and_indexes() -> None:
    op_ctx = Base.metadata.tables["mmm.operation_contexts"]
    assert op_ctx.c.workspace_id.nullable is False
    assert len(op_ctx.c.workspace_id.foreign_keys) == 0
    assert op_ctx.c.transaction_id.type.get_col_spec() == "xid8"

    fm = Base.metadata.tables["mmm.family_memberships"]
    active_period_idx = next(
        idx for idx in fm.indexes if idx.name == "uq_family_memberships_active_period"
    )
    assert active_period_idx.unique is True
    assert [col.name for col in active_period_idx.columns] == [
        "family_id",
        "workspace_membership_id",
    ]

    wm = Base.metadata.tables["mmm.workspace_memberships"]
    open_period_idx = next(idx for idx in wm.indexes if idx.name == "uq_ws_memberships_open_period")
    assert open_period_idx.unique is True
    assert [col.name for col in open_period_idx.columns] == ["workspace_id", "user_id"]

    ws = Base.metadata.tables["mmm.workspaces"]
    owner_fk = next(
        fk for fk in ws.foreign_key_constraints if fk.name == "fk_workspaces_current_owner"
    )
    assert owner_fk.deferrable is True
    assert owner_fk.initially == "DEFERRED"


def test_alembic_revision_chain_stops_at_0002b_harden_auth_locks_acls() -> None:
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    revisions = [rev.revision for rev in script.walk_revisions()]
    assert revisions == [
        "0002b_harden_auth_locks_acls",
        "0002a_email_otp",
        "0002_ws_wedding_family",
        "0001_identity_auth",
    ]
    assert not any("0003" in rev for rev in revisions)


def test_all_alembic_revision_ids_fit_varchar_32() -> None:
    """Default Alembic alembic_version.version_num is VARCHAR(32)."""
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    revisions = list(script.walk_revisions())
    assert len(revisions) > 0
    for rev in revisions:
        assert len(rev.revision) <= 32, (
            f"Revision ID {rev.revision!r} exceeds VARCHAR(32) ({len(rev.revision)} chars)"
        )
        if rev.down_revision is not None:
            down_revs = (
                rev.down_revision if isinstance(rev.down_revision, tuple) else (rev.down_revision,)
            )
            for down in down_revs:
                assert len(down) <= 32, (
                    f"down_revision {down!r} exceeds VARCHAR(32) ({len(down)} chars)"
                )


def test_returns_table_functions_qualify_update_targets() -> None:
    """Prevent PL/pgSQL OUT-parameter vs column AmbiguousColumn errors in UPDATE statements."""
    import re

    for filename in (
        "0001_foundation_identity_auth.py",
        "0002_foundation_workspace_wedding_family.py",
        "0002a_foundation_email_otp.py",
    ):
        source = (VERSIONS_DIR / filename).read_text(encoding="utf-8")
        for match in re.finditer(
            r"CREATE FUNCTION mmm\.(\w+)\(.*?RETURNS TABLE\s*\((.*?)\).*?AS \$\$(.*?)\$\$",
            source,
            flags=re.DOTALL,
        ):
            fn_name, returns_block, body = match.groups()
            out_cols = {
                line.strip().split()[0]
                for line in returns_block.splitlines()
                if line.strip() and not line.strip().startswith("--")
            }
            for upd in re.finditer(
                r"UPDATE\s+mmm\.\w+(?:\s+AS\s+(\w+))?.*?WHERE\s+(.*?);",
                body,
                flags=re.DOTALL,
            ):
                alias, where_clause = upd.groups()
                for col in out_cols:
                    # Reject bare OUT-parameter column references like `WHERE user_id = ...`
                    bare_ref = re.search(
                        rf"(?<![\w.]){re.escape(col)}(?=\s*(=|<>|IS\b))",
                        where_clause,
                    )
                    assert bare_ref is None, (
                        f"{filename}:{fn_name}: bare column {col!r} in UPDATE WHERE clause "
                        f"collides with RETURNS TABLE OUT parameter (alias={alias!r})"
                    )


def test_migrations_do_not_schema_qualify_sql_special_forms() -> None:
    """LEAST/GREATEST/COALESCE/NULLIF are SQL grammar forms, not pg_catalog functions."""
    import re

    pattern = re.compile(r"pg_catalog\.(least|greatest|coalesce|nullif)\s*\(", flags=re.IGNORECASE)
    for filename in (
        "0001_foundation_identity_auth.py",
        "0002_foundation_workspace_wedding_family.py",
        "0002a_foundation_email_otp.py",
    ):
        source = (VERSIONS_DIR / filename).read_text(encoding="utf-8")
        assert pattern.search(source) is None, f"Invalid pg_catalog special form in {filename}"


def test_migration_sources_respect_security_and_dfr_invariants() -> None:
    rev1 = (VERSIONS_DIR / "0001_foundation_identity_auth.py").read_text(encoding="utf-8")
    rev2 = (VERSIONS_DIR / "0002_foundation_workspace_wedding_family.py").read_text(
        encoding="utf-8"
    )
    rev2a = (VERSIONS_DIR / "0002a_foundation_email_otp.py").read_text(encoding="utf-8")

    for text in (rev1, rev2, rev2a):
        # Every SQL SECURITY DEFINER clause must pair with the fixed search_path clause.
        secdef_lines = [
            line.strip() for line in text.splitlines() if line.strip() == "SECURITY DEFINER"
        ]
        assert len(secdef_lines) > 0
        assert len(secdef_lines) == text.count("SET search_path = pg_catalog, mmm, pg_temp")
        assert "pgcrypto" not in text.lower()
        assert "actor_user_id UUID" not in text.split("CREATE TABLE")[0]

    assert rev2a.index("GRANT EXECUTE ON FUNCTION {sig} TO mmm_auth_app") < rev2a.index(
        "ALTER FUNCTION {sig} OWNER TO mmm_auth_executor"
    )
    assert "REVOKE ALL ON TABLE mmm.email_otp_challenges" in rev2a

    # Deferred / disallowed surfaces must not appear in grants or code.
    assert "end_family_membership" not in rev2 or "EXCLUDES end_family_membership" in rev2
    assert "GRANT EXECUTE ON FUNCTION mmm.end_family_membership" not in rev2
    assert "WORKSPACE_MEMBERSHIP_ENDED" not in rev2.replace(
        "no WORKSPACE_MEMBERSHIP_ENDED", ""
    ).replace("zero WORKSPACE_MEMBERSHIP_ENDED", "")
    assert 'validator_sig = "mmm.validate_session_for_operation(BYTEA, BOOLEAN)"' in rev1
    assert "GRANT EXECUTE ON FUNCTION {validator_sig} TO mmm_operation_executor" in rev1
    assert rev1.index("GRANT EXECUTE ON FUNCTION {validator_sig}") < rev1.index(
        "ALTER FUNCTION {validator_sig} OWNER TO mmm_auth_executor"
    )
    assert rev2.index("GRANT EXECUTE ON FUNCTION {sig} TO mmm_app") < rev2.rindex(
        "ALTER FUNCTION {sig} OWNER TO mmm_operation_executor"
    )
    assert "UNIQUE (family_id, workspace_membership_id)" not in rev2 or (
        "ON mmm.family_memberships (family_id, workspace_membership_id)" in rev2
    )
    assert "NEW.joined_at <> OLD.joined_at" in rev2
    assert rev2.count("NEW.joined_at <> OLD.joined_at") == 2


@pytest.mark.parametrize("bad_port", [5432, 5433])
def test_migration_guard_blocks_pg14_and_pg19_ports(bad_port: int) -> None:
    with pytest.raises(RuntimeError, match="forbidden"):
        validate_migration_target_config(
            db_name="make_my_marriage_dev",
            db_port=bad_port,
            db_user="mmm_migrator",
        )


@pytest.mark.parametrize("bad_db", ["postgres", "template1", "other_app", "make_my_marriage_prod"])
def test_migration_guard_blocks_unexpected_databases(bad_db: str) -> None:
    with pytest.raises(RuntimeError, match="unexpected database"):
        validate_migration_target_config(
            db_name=bad_db,
            db_port=5434,
            db_user="mmm_migrator",
        )


@pytest.mark.parametrize("bad_user", [None, "postgres", "mmm_app", "mmm_auth_app"])
def test_migration_guard_blocks_wrong_login_role(bad_user: str | None) -> None:
    with pytest.raises(RuntimeError, match="login role"):
        validate_migration_target_config(
            db_name="make_my_marriage_dev",
            db_port=5434,
            db_user=bad_user,
        )


def test_migration_guard_allows_dev_and_disposable_test_dbs() -> None:
    validate_migration_target_config(
        db_name="make_my_marriage_dev",
        db_port=5434,
        db_user="mmm_migrator",
    )
    validate_migration_target_config(
        db_name="make_my_marriage_test_run_20261228",
        db_port=5434,
        db_user="mmm_migrator",
    )


def test_verify_migration_version_string_requires_pg18() -> None:
    verify_migration_version_string("PostgreSQL 18.7 on x86_64-windows")
    for bad in ("PostgreSQL 14.12", "PostgreSQL 19.0", "MySQL 8.0"):
        with pytest.raises(RuntimeError, match="unsupported PostgreSQL"):
            verify_migration_version_string(bad)


def test_verify_and_assume_schema_owner_switches_role_and_verifies() -> None:
    conn = Mock()
    first_result = Mock()
    first_result.one.return_value = (
        "PostgreSQL 18.7 on x86_64-windows",
        5434,
        "make_my_marriage_test_abc123",
        "mmm_migrator",
        "mmm_migrator",
    )
    second_result = Mock()
    second_result.one.return_value = ("mmm_migrator", "mmm_schema_owner")
    conn.execute.side_effect = [first_result, Mock(), second_result]

    verify_and_assume_schema_owner(
        conn,
        expected_db_name="make_my_marriage_test_abc123",
        expected_port=5434,
    )

    assert conn.execute.call_count == 3
    assert "SET ROLE mmm_schema_owner" in str(conn.execute.call_args_list[1].args[0])


def test_verify_and_assume_schema_owner_rejects_wrong_session_user() -> None:
    conn = Mock()
    first_result = Mock()
    first_result.one.return_value = (
        "PostgreSQL 18.7 on x86_64-windows",
        5434,
        "make_my_marriage_test_abc123",
        "postgres",
        "postgres",
    )
    conn.execute.return_value = first_result

    with pytest.raises(RuntimeError, match="Unexpected session_user"):
        verify_and_assume_schema_owner(
            conn,
            expected_db_name="make_my_marriage_test_abc123",
            expected_port=5434,
        )


def test_metadata_tables_have_primary_keys() -> None:
    # Sanity check that SQLAlchemy inspection stays circular-import free.
    assert inspect(Base.metadata.tables["mmm.users"]).c.id.primary_key is True


@pytest.mark.parametrize("bad_port", [None, "", "abc", "5432", "5433", "5435"])
def test_conftest_admin_config_rejects_missing_or_wrong_port(bad_port: str | None) -> None:
    from tests.integration.conftest import validate_test_admin_config

    with pytest.raises(RuntimeError):
        validate_test_admin_config(
            host="127.0.0.1",
            port_raw=bad_port,
            user="postgres",
            password="test-only-password",
        )


def test_conftest_admin_config_accepts_explicit_loopback_5434() -> None:
    from tests.integration.conftest import validate_test_admin_config

    cfg = validate_test_admin_config(
        host="127.0.0.1",
        port_raw="5434",
        user="postgres",
        password="test-only-password",
    )
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 5434
    assert cfg.user == "postgres"


def test_conftest_admin_config_rejects_non_loopback_host() -> None:
    from tests.integration.conftest import validate_test_admin_config

    with pytest.raises(RuntimeError, match="non-loopback"):
        validate_test_admin_config(
            host="0.0.0.0",
            port_raw="5434",
            user="postgres",
            password="test-only-password",
        )


def _baseline_acl_rows(
    *,
    omit_usage_role: str | None = None,
    extra_rows: list[tuple[str, str, str, bool]] | None = None,
) -> list[tuple[str, str, str, bool]]:
    roles = [
        "mmm_app",
        "mmm_auth_app",
        "mmm_operation_executor",
        "mmm_auth_executor",
        "mmm_history_writer",
    ]
    rows: list[tuple[str, str, str, bool]] = [
        ("mmm", "mmm_schema_owner", "CREATE", True),
        ("mmm", "mmm_schema_owner", "USAGE", True),
    ]
    for role in roles:
        if role != omit_usage_role:
            rows.append(("mmm", role, "USAGE", False))
    if extra_rows:
        rows.extend(extra_rows)
    return rows


def _make_fake_conn(acl_rows: list[tuple[str, str, str, bool]], edges=None) -> Mock:
    conn = Mock()
    edge_result = Mock()
    edge_result.all.return_value = edges or []
    acl_result = Mock()
    acl_result.all.return_value = acl_rows
    conn.execute.side_effect = [edge_result, acl_result]
    ctx = Mock()
    ctx.__enter__ = Mock(return_value=conn)
    ctx.__exit__ = Mock(return_value=False)
    engine = Mock()
    engine.connect.return_value = ctx
    return engine


def test_failed_pre_drop_verification_preserves_disposable_db(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.integration import conftest as cf

    evidence = tmp_path / "evidence.txt"
    monkeypatch.setenv("MMM_TEST_SCHEMA_EVIDENCE_PATH", str(evidence))
    drop_mock = Mock()
    monkeypatch.setattr(cf, "_drop_disposable_db", drop_mock)

    admin_engine = _make_fake_conn(
        _baseline_acl_rows(extra_rows=[("mmm", "mmm_auth_executor", "CREATE", False)])
    )
    cfg = cf.AdminTargetConfig("127.0.0.1", 5434, "postgres", "test-only")

    with pytest.raises(RuntimeError, match="PRESERVED") as exc_info:
        cf._finalize_disposable_db(
            admin_cfg=cfg,
            db_name="make_my_marriage_test_deadbeef1234",
            run_id="deadbeef1234",
            db_created=True,
            comment_written=True,
            db_admin_engine=admin_engine,
            migrator_engine=Mock(),
            app_engine=Mock(),
            auth_engine=Mock(),
        )

    drop_mock.assert_not_called()
    admin_engine.dispose.assert_called_once()
    msg = str(exc_info.value)
    assert "make_my_marriage_test_deadbeef1234" in msg
    assert "deadbeef1234" in msg
    text = evidence.read_text(encoding="utf-8")
    assert "BEFORE_DROP_SCHEMA_CHECK=FAIL" in text
    assert "DB_PRESERVED_FOR_INSPECTION=TRUE" in text


def test_successful_pre_drop_verification_drops_only_exact_run_tagged_db(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.integration import conftest as cf

    evidence = tmp_path / "evidence.txt"
    monkeypatch.setenv("MMM_TEST_SCHEMA_EVIDENCE_PATH", str(evidence))
    drop_mock = Mock()
    monkeypatch.setattr(cf, "_drop_disposable_db", drop_mock)

    admin_engine = _make_fake_conn(_baseline_acl_rows())
    cfg = cf.AdminTargetConfig("127.0.0.1", 5434, "postgres", "test-only")

    cf._finalize_disposable_db(
        admin_cfg=cfg,
        db_name="make_my_marriage_test_a1b2c3d4e5f6",
        run_id="a1b2c3d4e5f6",
        db_created=True,
        comment_written=True,
        db_admin_engine=admin_engine,
        migrator_engine=Mock(),
        app_engine=Mock(),
        auth_engine=Mock(),
    )

    drop_mock.assert_called_once_with(
        cfg,
        db_name="make_my_marriage_test_a1b2c3d4e5f6",
        run_id="a1b2c3d4e5f6",
        comment_written=True,
    )
    admin_engine.dispose.assert_called_once()
    text = evidence.read_text(encoding="utf-8")
    assert "BEFORE_DROP_SCHEMA_CHECK=PASS" in text
    assert "DB_PRESERVED_FOR_INSPECTION=FALSE" in text
    assert "MISSING_BASELINE_MMM_USAGE_ROLES=" in text


@pytest.mark.parametrize(
    "missing_role",
    [
        "mmm_app",
        "mmm_auth_app",
        "mmm_operation_executor",
        "mmm_auth_executor",
        "mmm_history_writer",
    ],
)
def test_missing_baseline_usage_grant_fails_verification(
    missing_role: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.integration import conftest as cf

    evidence = tmp_path / "evidence.txt"
    monkeypatch.setenv("MMM_TEST_SCHEMA_EVIDENCE_PATH", str(evidence))
    drop_mock = Mock()
    monkeypatch.setattr(cf, "_drop_disposable_db", drop_mock)

    admin_engine = _make_fake_conn(_baseline_acl_rows(omit_usage_role=missing_role))
    cfg = cf.AdminTargetConfig("127.0.0.1", 5434, "postgres", "test-only")

    with pytest.raises(RuntimeError, match="Missing baseline USAGE") as exc_info:
        cf._finalize_disposable_db(
            admin_cfg=cfg,
            db_name="make_my_marriage_test_001122334455",
            run_id="001122334455",
            db_created=True,
            comment_written=True,
            db_admin_engine=admin_engine,
            migrator_engine=Mock(),
            app_engine=Mock(),
            auth_engine=Mock(),
        )

    drop_mock.assert_not_called()
    assert missing_role in str(exc_info.value)
    text = evidence.read_text(encoding="utf-8")
    assert "EXPECTED_BASELINE_MMM_USAGE_ROLES=" in text
    assert "ACTUAL_BASELINE_MMM_USAGE_ROLES=" in text
    assert f"MISSING_BASELINE_MMM_USAGE_ROLES={missing_role}" in text
    assert "DB_PRESERVED_FOR_INSPECTION=TRUE" in text


@pytest.mark.parametrize(
    ("schema_name", "extra_grantee"),
    [
        ("mmm", "mmm_migrator"),
        ("mmm", "PUBLIC"),
        ("public", "mmm_app"),
        ("public", "PUBLIC"),
    ],
)
def test_unexpected_additional_usage_grant_fails_verification(
    schema_name: str,
    extra_grantee: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.integration import conftest as cf

    evidence = tmp_path / "evidence.txt"
    monkeypatch.setenv("MMM_TEST_SCHEMA_EVIDENCE_PATH", str(evidence))
    drop_mock = Mock()
    monkeypatch.setattr(cf, "_drop_disposable_db", drop_mock)

    admin_engine = _make_fake_conn(
        _baseline_acl_rows(extra_rows=[(schema_name, extra_grantee, "USAGE", False)])
    )
    cfg = cf.AdminTargetConfig("127.0.0.1", 5434, "postgres", "test-only")

    with pytest.raises(RuntimeError, match="Unexpected schema USAGE") as exc_info:
        cf._finalize_disposable_db(
            admin_cfg=cfg,
            db_name="make_my_marriage_test_66778899aabb",
            run_id="66778899aabb",
            db_created=True,
            comment_written=True,
            db_admin_engine=admin_engine,
            migrator_engine=Mock(),
            app_engine=Mock(),
            auth_engine=Mock(),
        )

    drop_mock.assert_not_called()
    assert extra_grantee in str(exc_info.value)
    text = evidence.read_text(encoding="utf-8")
    assert "BEFORE_DROP_SCHEMA_CHECK=FAIL" in text
    assert "DB_PRESERVED_FOR_INSPECTION=TRUE" in text


def test_ps_runner_cannot_report_pass_when_db_preserved_after_cleanup_failure() -> None:
    raw_path = os.environ.get("MMM_D6_D7_RUNNER_PATH")
    if not raw_path:
        pytest.skip("MMM_D6_D7_RUNNER_PATH is unset; external runner script is not repo-tracked.")
    script_path = Path(raw_path)
    if not script_path.is_file():
        raise FileNotFoundError(f"MMM_D6_D7_RUNNER_PATH does not exist: {script_path}")
    script = script_path.read_text(encoding="utf-8")

    # Never deletes pre-existing disposable DBs and never runs DROP DATABASE.
    assert "DROP DATABASE" not in script.upper()
    assert "CASCADE" not in script.upper()
    assert "if ($preTestDbCount -ne 0)" in script
    # Explicit post-run preservation & residual DB checks feed $cleanupErrors.
    assert "DB_PRESERVED_FOR_INSPECTION=TRUE" in script
    assert "BEFORE_DROP_SCHEMA_CHECK=PASS" in script
    assert "if ($postTestDbCount -ne 0)" in script
    # PASS requires all positive conditions simultaneously; preserved DB sets cleanupErrors > 0.
    pass_guard = (
        "if ($preRunPassed -and $testRan -and ($testExit -eq 0) "
        "-and $cleanupChecked -and ($cleanupErrors.Count -eq 0))"
    )
    assert pass_guard in script
    assert script.count("D6/D7_FINAL_STATUS=PASS") == 1
