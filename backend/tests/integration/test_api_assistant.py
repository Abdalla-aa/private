"""FR-04/05/06: forecasts with flags and fallback; assistant jobs end to end through the real worker pipeline
(retrieval, prompt, mock model, 8 checks); admission, idempotency, cancel and failure branches (IT-QUEUE)."""

import uuid

import pytest

pytestmark = pytest.mark.integration


def ask(session, question, *, unit="U01", language="en", key=None, horizon=6):
    headers = {"Idempotency-Key": key} if key else None
    return session.post(
        "/assistant/jobs",
        json={"unit_id": unit, "language": language, "question": question, "horizon_months": horizon},
        headers=headers,
    )


# ------------------------------------------------------------------ forecasts
def test_forecast_view_from_prewarmed_cache(login):
    body = login("ana.one").get("/units/U01/forecast?horizon=6").json()
    assert body["cache"] == "hit" and body["fallback"] is False and body["policy"] == "auto-cv-v2"
    assert len(body["points"]) == 6 and body["points"][0]["month"] == "2026-11"
    for p in body["points"]:
        assert p["p10"] <= p["p50"] <= p["p90"]
    assert body["forecast_card_id"].startswith("FC-U01-2026-10@")


def test_flags_follow_the_current_threshold(login):
    analyst, admin = login("ana.one"), login("adm.one")
    view = analyst.get("/units/U02/forecast?horizon=3").json()
    above = round(view["points"][-1]["p90"] + 5, 1)
    assert admin.send("PUT", "/admin/thresholds", json={"unit_id": "U02", "threshold_pct": above}).status_code == 200
    flagged = analyst.get("/units/U02/forecast?horizon=3").json()
    assert flagged["threshold"] == above and flagged["cache"] == "hit"  # flags are not cached; the forecast is
    assert {"lower_bound_below_threshold", "interval_below_threshold"} <= set(flagged["flags"])
    admin.send("PUT", "/admin/thresholds", json={"unit_id": "U02", "threshold_pct": 1.0})
    assert login("ana.one").get("/units/U02/forecast?horizon=3").json()["flags"] == []


def test_forecast_service_down_gives_labelled_fallback(app, login, superuser_conn):
    application, _ = app
    ctx = application.state.ctx
    superuser_conn.execute("DELETE FROM forecast_run WHERE unit_id = 'U05'")
    original = ctx.forecasting.client.base_url
    ctx.forecasting.client.base_url = "http://127.0.0.1:9"  # nothing listens there
    try:
        body = login("ana.one").get("/units/U05/forecast?horizon=12").json()
    finally:
        ctx.forecasting.client.base_url = original
    assert body["fallback"] is True and body["model_spec"] == "SNAIVE(12) fallback" and body["cache"] == "miss"
    (cached,) = superuser_conn.execute("SELECT count(*) FROM forecast_run WHERE unit_id = 'U05'").fetchone()
    assert cached == 0  # a fallback is never cached


# ------------------------------------------------------------------ assistant end to end
def test_english_question_end_to_end(login, worker):
    s = login("ana.one")
    res = ask(s, "What is the readiness forecast for the next 6 months and is it below the threshold?")
    assert res.status_code == 202 and res.json()["queue_position"] >= 1
    job_id = res.json()["job_id"]
    assert s.get(f"/assistant/jobs/{job_id}").json()["status"] == "queued"
    assert worker.drain() == 1
    job = s.get(f"/assistant/jobs/{job_id}").json()
    assert job["status"] == "succeeded", job
    assert job["model"] == "mock-deterministic" and "mock" in job["result"]["label"]
    assert job["checks"]["passed"] == 8 and job["result"]["status"] == "answered"
    claim = job["result"]["claims"][0]
    assert claim["refs"] == ["FC"] and claim["evidence_ids"][0].startswith("FC-U01-2026-10@")
    assert {e["alias"] for e in job["evidence"]} >= {"FC", "E1"}
    assert job["forecast"]["horizon"] == 6 and job["snapshot_version"] == "synth-v1"
    assert set(job["timing_ms"]) >= {"queue", "forecast", "retrieval", "generation", "validation", "total"}


def test_arabic_question_end_to_end(login, worker):
    s = login("ana.two")
    res = ask(s, "ما توقع الجاهزية للأشهر القادمة؟", language="ar", unit="U02")
    worker.drain()
    job = s.get(f"/assistant/jobs/{res.json()['job_id']}").json()
    assert job["status"] == "succeeded" and job["language"] == "ar"
    assert job["result"]["status"] == "answered"
    assert any("؀" <= ch <= "ۿ" for ch in job["result"]["summary"])


@pytest.mark.parametrize(
    ("language", "question"),
    [("en", "How many assets were ready in the latest month?"), ("ar", "كم عدد الأصول الجاهزة في آخر شهر؟")],
)
def test_current_state_question_retrieves_the_latest_card(login, worker, language, question):
    s = login("ana.one")
    res = ask(s, question, language=language)
    worker.drain()
    job = s.get(f"/assistant/jobs/{res.json()['job_id']}").json()
    ids = [e["evidence_id"] for e in job["evidence"]]
    assert "EV-RDY-U01-2026-10@v1" in ids, ids  # recency leg (retrieval policy r2)


def test_question_naming_a_year_can_reach_older_cards(login, worker):
    s = login("ana.one")
    res = ask(s, "How many assets were ready in 2023?")
    worker.drain()
    job = s.get(f"/assistant/jobs/{res.json()['job_id']}").json()
    months = {e["reporting_month"] for e in job["evidence"] if e["source"] == "readiness"}
    assert any(m and m < "2025-11" for m in months), months


def test_unanswerable_question_gets_insufficient_evidence(login, worker):
    s = login("ana.one")
    res = ask(s, "Why did the readiness drop and who is to blame?")
    worker.drain()
    job = s.get(f"/assistant/jobs/{res.json()['job_id']}").json()
    assert job["status"] == "succeeded" and job["result"]["status"] == "insufficient_evidence"
    assert job["result"]["claims"] == []


def test_one_active_job_per_user_and_idempotent_replay(login, worker):
    s = login("ana.one")
    key = str(uuid.uuid4())
    first = ask(s, "Summarise the maintenance backlog.", key=key)
    replay = ask(s, "Summarise the maintenance backlog.", key=key)
    assert first.status_code == replay.status_code == 202
    assert replay.json()["job_id"] == first.json()["job_id"] and replay.json()["replayed"] is True
    reused = ask(s, "A different question entirely.", key=key)
    assert reused.status_code == 422 and reused.json()["title"] == "idempotency_key_reused"
    second = ask(s, "Another question about budget execution.")
    assert second.status_code == 429 and second.json()["title"] == "user_job_limit"
    worker.drain()


def test_cancel_queued_job(login, worker):
    s = login("ana.one")
    job_id = ask(s, "What does the budget execution look like?").json()["job_id"]
    assert s.post(f"/assistant/jobs/{job_id}/cancel").json()["status"] == "cancelled"
    assert s.post(f"/assistant/jobs/{job_id}/cancel").json()["status"] == "cancelled"  # idempotent
    assert worker.drain() == 0
    assert s.get(f"/assistant/jobs/{job_id}").json()["status"] == "cancelled"
    finished = ask(s, "Readiness forecast please").json()["job_id"]
    worker.drain()
    assert s.post(f"/assistant/jobs/{finished}/cancel").json()["title"] == "job_finished"


def test_other_users_cannot_see_a_job(login, worker):
    owner = login("ana.one")
    job_id = ask(owner, "Readiness forecast for U01").json()["job_id"]
    worker.drain()
    assert login("ana.two").get(f"/assistant/jobs/{job_id}").status_code == 404  # same units, not the owner
    assert login("ana.three").get(f"/assistant/jobs/{job_id}").status_code == 404
    assert login("ana.one").get("/assistant/jobs/not-a-uuid").status_code == 404


def test_leader_and_admin_cannot_use_the_assistant(login):
    assert ask(login("lead.one"), "Forecast?").json()["title"] == "role_forbidden"
    assert ask(login("adm.one"), "Forecast?", unit="U01").json()["title"] == "role_forbidden"


def test_queue_admission_refuses_when_full(login, worker, superuser_conn):
    # Four analysts on U04 fill 2 active + 2 waiting slots; with no workers running every job stays queued.
    sessions = [login(name) for name in ("ana.four", "ana.five", "ana.six")]
    accepted = [ask(s, "Readiness forecast for U04", unit="U04") for s in sessions]
    assert [r.status_code for r in accepted] == [202, 202, 202]
    superuser_conn.execute("UPDATE assistant_job SET status = 'running' WHERE id = %s", (accepted[0].json()["job_id"],))
    superuser_conn.execute("UPDATE assistant_job SET status = 'running' WHERE id = %s", (accepted[1].json()["job_id"],))
    # 2 running + 1 queued: one waiting slot is left, so the next submitter is admitted at position 4
    fourth = ask(login("ana.one"), "Readiness forecast", unit="U01")
    assert fourth.status_code == 202 and fourth.json()["queue_position"] == 4
    refused = ask(login("ana.two"), "Readiness forecast", unit="U01")
    assert refused.status_code == 503 and refused.json()["title"] == "assistant_busy"
    assert int(refused.headers["Retry-After"]) >= 1
    superuser_conn.execute("UPDATE assistant_job SET status = 'cancelled' WHERE status IN ('queued', 'running')")


def test_kill_switch_refuses_jobs_and_is_announced(app, login):
    application, _ = app
    settings = application.state.ctx.settings
    settings.assistant_enabled = False
    try:
        s = login("ana.one")
        assert s.get("/auth/me").json()["assistant_enabled"] is False
        res = ask(s, "Readiness forecast")
        assert res.status_code == 503 and res.json()["title"] == "assistant_disabled"
        assert s.get("/units/U01/forecast?horizon=6").status_code == 200  # forecasts keep working
        assert s.post("/briefs", json={"unit_id": "U01", "title": "Template while switched off"}).status_code == 201
    finally:
        settings.assistant_enabled = True


def test_breaker_open_refuses_before_creating_a_job(login, superuser_conn):
    superuser_conn.execute("UPDATE circuit_state SET open_until = now() + interval '60 seconds'")
    try:
        res = ask(login("ana.one"), "Readiness forecast")
        assert res.status_code == 503 and res.json()["title"] == "assistant_unavailable"
    finally:
        superuser_conn.execute("UPDATE circuit_state SET open_until = NULL, consecutive_failures = 0")


def test_revoked_assignment_fails_the_job_as_forbidden(login, worker, users, superuser_conn):
    s = login("ana.three")
    job_id = ask(s, "Readiness forecast for U03", unit="U03").json()["job_id"]
    superuser_conn.execute("DELETE FROM user_unit_assignment WHERE user_id = %s", (users["ana.three"],))
    try:
        worker.drain()
        (status, code) = superuser_conn.execute(
            "SELECT status, error_code FROM assistant_job WHERE id = %s", (job_id,)
        ).fetchone()
        assert (status, code) == ("failed", "forbidden")
    finally:
        superuser_conn.execute("INSERT INTO user_unit_assignment VALUES (%s, 'U03')", (users["ana.three"],))
