"""The migration builds the full schema with RLS, definer functions and least-privilege grants."""

import pytest

pytestmark = pytest.mark.integration


def test_all_tables_exist(superuser_conn):
    rows = superuser_conn.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
        "AND table_name <> 'alembic_version'"
    ).fetchone()
    assert rows[0] == 36


def test_rls_forced_on_unit_tables(superuser_conn):
    rows = superuser_conn.execute(
        "SELECT relname FROM pg_class WHERE relrowsecurity AND relforcerowsecurity ORDER BY relname"
    ).fetchall()
    names = {r[0] for r in rows}
    for table in (
        "readiness_monthly",
        "evidence_item",
        "assistant_job",
        "assistant_result",
        "brief_revision",
        "brief_transition",
        "feedback",
        "threshold_config",
        "forecast_run",
    ):
        assert table in names


def test_definer_functions_owned_by_definer(superuser_conn):
    rows = superuser_conn.execute(
        "SELECT p.proname, r.rolname FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner "
        "WHERE p.proname LIKE 'rfa_%' AND p.prosecdef"
    ).fetchall()
    owners = dict(rows)
    for fn in ("rfa_claim_job", "rfa_queue_state", "rfa_four_eyes", "rfa_reap_jobs", "rfa_delete_user_jobs"):
        assert owners[fn] == "rfa_definer"


def test_api_role_cannot_bypass_rls(superuser_conn):
    rows = dict(superuser_conn.execute("SELECT rolname, rolbypassrls FROM pg_roles WHERE rolname LIKE 'rfa_%'").fetchall())
    assert rows["rfa_api"] is False and rows["rfa_worker"] is False and rows["rfa_scheduler"] is False
    assert rows["rfa_ingest"] is True and rows["rfa_retention"] is True
