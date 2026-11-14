"""Row-level security with a forgotten filter (IT-ACCESS), admin functions (FR-10), feedback triage (FR-09),
deletion requests that survive a restore (FR-11), health and metrics (I13)."""

import json

import psycopg
import pytest

pytestmark = pytest.mark.integration

RLS_TABLES = ["readiness_monthly", "budget_monthly", "maintenance_monthly", "personnel_monthly", "evidence_item",
              "snapshot_evidence", "forecast_run", "assistant_job", "assistant_result", "feedback", "brief",
              "brief_revision", "brief_revision_evidence", "brief_transition"]


@pytest.mark.parametrize("table", RLS_TABLES)
def test_forgotten_where_clause_returns_only_scoped_units(seeded, table, worker, login):
    from rfa.config import get_settings

    with psycopg.connect(get_settings().dsn("api")) as conn:
        conn.execute("SELECT set_config('rfa.unit_ids', 'U01', false)")
        units = {r[0] for r in conn.execute(f"SELECT DISTINCT unit_id FROM {table}").fetchall()}
        assert units <= {"U01"}
        conn.execute("SELECT set_config('rfa.unit_ids', '', false)")
        (count,) = conn.execute(f"SELECT count(*) FROM {table}").fetchone()
        assert count == 0


def test_rls_check_blocks_writes_outside_scope(seeded, users):
    from rfa.config import get_settings

    with psycopg.connect(get_settings().dsn("api")) as conn:
        conn.execute("SELECT set_config('rfa.unit_ids', 'U01', false)")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("INSERT INTO brief (unit_id, title, created_by) VALUES ('U03', 'not mine', %s)",
                         (users["ana.one"],))


def test_default_threshold_visible_without_scope(seeded):
    from rfa.config import get_settings

    with psycopg.connect(get_settings().dsn("api")) as conn:
        rows = conn.execute("SELECT unit_id FROM threshold_config").fetchall()
    assert rows and all(r[0] is None for r in rows)


# ------------------------------------------------------------------ admin
def test_admin_creates_users_with_password_policy(login):
    admin = login("adm.one")
    weak = admin.post("/admin/users", json={"username": "weak.user", "role": "analyst",
                                            "initial_password": "weak.user-password", "units": ["U01"]})
    assert weak.status_code == 422 and weak.json()["title"] == "weak_password"
    ok = admin.post("/admin/users", json={"username": "fresh.analyst", "role": "analyst",
                                          "initial_password": "Granite-Window-381", "units": ["U07"]})
    assert ok.status_code == 201 and ok.json()["must_change_password"] is True and ok.json()["units"] == ["U07"]
    dup = admin.post("/admin/users", json={"username": "fresh.analyst", "role": "analyst",
                                           "initial_password": "Granite-Window-381"})
    assert dup.status_code == 409 and dup.json()["title"] == "username_taken"
    unknown = admin.post("/admin/users", json={"username": "x.y.z", "role": "analyst",
                                               "initial_password": "Granite-Window-381", "units": ["U55"]})
    assert unknown.status_code == 422


def test_assignment_change_revokes_sessions(login, users):
    analyst = login("ana.five")
    assert analyst.get("/units").status_code == 200
    res = login("adm.one").send("PUT", f"/admin/users/{users['ana.five']}/assignments",
                                json={"unit_ids": ["U04", "U08"]})
    assert res.status_code == 200 and res.json()["units"] == ["U04", "U08"]
    assert analyst.get("/units").status_code == 401
    assert [u["unit_id"] for u in login("ana.five").get("/units").json()] == ["U04", "U08"]


def test_non_admins_cannot_use_admin_routes(login):
    for name in ("ana.one", "lead.one"):
        assert login(name).get("/admin/users").json()["title"] == "role_forbidden"


def test_audit_log_has_no_free_text(login):
    admin = login("adm.one")
    assert admin.send("PUT", "/admin/thresholds", json={"unit_id": None, "threshold_pct": 65.0}).status_code == 200
    rows = admin.get("/admin/audit?limit=200").json()
    actions = {r["action"] for r in rows}
    assert {"auth.login", "admin.threshold"} <= actions
    assert all(r["actor_ref"].startswith(("u_", "system:", "anonymous")) for r in rows)


def test_quality_report(login):
    report = login("adm.one").get("/admin/quality").json()
    assert report["snapshot_version"] == "synth-v1" and set(report["sources"]) == {
        "readiness", "budget", "maintenance", "personnel"}
    assert "psi" in report["distribution"]["readiness_pct"]
    assert {r["reason_code"] for r in report["quarantine_reasons"]} >= {"unknown_unit", "wrong_currency"}


# ------------------------------------------------------------------ feedback
def test_feedback_submit_and_triage(login, worker):
    analyst = login("ana.two")
    job_id = analyst.post("/assistant/jobs", json={"unit_id": "U01", "language": "en",
                                                   "question": "Readiness forecast"}).json()["job_id"]
    worker.drain()
    res = analyst.post("/feedback", json={"target_type": "job", "target_id": job_id, "category": "wrong_fact",
                                          "comment": "The backlog number looks off."})
    assert res.status_code == 201
    feedback_id = res.json()["feedback_id"]
    foreign = login("ana.three").post("/feedback", json={"target_type": "job", "target_id": job_id,
                                                         "category": "other"})
    assert foreign.status_code == 404
    admin = login("adm.one")
    assert any(f["feedback_id"] == feedback_id for f in admin.get("/admin/feedback?status=new").json())
    triaged = admin.send("PATCH", f"/admin/feedback/{feedback_id}",
                         json={"triage_status": "regression_case", "note": "rewritten as synthetic case FB-001"})
    assert triaged.status_code == 200 and triaged.json()["triage_status"] == "regression_case"


# ------------------------------------------------------------------ privacy (FR-11)
def test_deletion_request_deletes_and_is_logged(login, worker, superuser_conn, users):
    from rfa.config import get_settings

    s = login("ana.two")
    s.post("/assistant/jobs", json={"unit_id": "U02", "language": "en", "question": "Readiness forecast"})
    worker.drain()
    res = s.post("/me/deletion-requests", json={"scope": "my_questions_and_results"})
    assert res.status_code == 201 and res.json()["deleted"]["jobs"] >= 1
    (left,) = superuser_conn.execute("SELECT count(*) FROM assistant_job WHERE user_id = %s",
                                     (users["ana.two"],)).fetchone()
    assert left == 0
    log_lines = get_settings().deletion_log.read_text().splitlines()
    assert json.loads(log_lines[-1])["user_id"] == users["ana.two"]
    assert s.get("/me/deletion-requests").json()[0]["deleted"]["jobs"] >= 1


def test_restore_reapplies_the_deletion_log(login, worker, superuser_conn, users, capsys):
    from rfa.cli import main

    # Simulate a restore that brings back a deleted question of ana.two
    superuser_conn.execute(
        "INSERT INTO assistant_job (user_id, unit_id, kind, language, question, horizon_months, status, deadline_at, "
        "manifest_id) VALUES (%s, 'U02', 'answer', 'en', 'restored question', 6, 'succeeded', now(), 'rm-test')",
        (users["ana.two"],))
    main(["restore-deletions"])
    (left,) = superuser_conn.execute("SELECT count(*) FROM assistant_job WHERE user_id = %s",
                                     (users["ana.two"],)).fetchone()
    assert left == 0
    assert "re-applied" in capsys.readouterr().out


def test_deletion_refused_while_a_job_runs(login, superuser_conn, users):
    s = login("ana.six")
    job_id = s.post("/assistant/jobs", json={"unit_id": "U04", "language": "en",
                                             "question": "Readiness forecast"}).json()["job_id"]
    superuser_conn.execute("UPDATE assistant_job SET status = 'running' WHERE id = %s", (job_id,))
    try:
        res = s.post("/me/deletion-requests", json={})
        assert res.status_code == 409 and res.json()["title"] == "job_running"
    finally:
        superuser_conn.execute("UPDATE assistant_job SET status = 'cancelled' WHERE id = %s", (job_id,))


# ------------------------------------------------------------------ health and metrics
def test_health_and_metrics(app):
    _, client = app
    assert client.get("/health/live").json()["status"] == "ok"
    ready = client.get("/health/ready")
    assert ready.status_code == 200 and ready.json()["checks"]["db"] == "ok"
    metrics = client.get("/metrics").text
    assert "http_request_duration_seconds" in metrics and "rfa_login_total" in metrics
