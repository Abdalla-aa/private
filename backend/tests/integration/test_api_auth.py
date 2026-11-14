"""FR-01 / NFR-03: sign-in, sessions, CSRF, forced password change, throttling and unit scope (IT-SESSION,
IT-CSRF, IT-ACCESS)."""

import pytest
from conftest import PASSWORD

pytestmark = pytest.mark.integration


def test_login_sets_httponly_strict_cookie_and_returns_csrf(app):
    _, client = app
    res = client.post("/api/v1/auth/login", json={"username": "ana.one", "password": PASSWORD})
    assert res.status_code == 200
    assert res.json()["csrf_token"] and res.json()["must_change_password"] is False
    cookie = res.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_wrong_password_and_unknown_user_get_the_same_error(app):
    _, client = app
    a = client.post("/api/v1/auth/login", json={"username": "ana.three", "password": "nope-nope-nope"})
    b = client.post("/api/v1/auth/login", json={"username": "nobody.here", "password": "nope-nope-nope"})
    assert a.status_code == b.status_code == 401
    assert a.json()["title"] == b.json()["title"] == "invalid_credentials"
    assert a.headers["content-type"].startswith("application/problem+json")


def test_repeated_failures_are_throttled(app):
    _, client = app
    codes = [
        client.post(
            "/api/v1/auth/login",
            json={"username": "ana.four", "password": "wrong-password-x"},
            headers={"X-Real-IP": "10.9.9.9"},
        ).status_code
        for _ in range(6)
    ]
    assert codes[:4] == [401, 401, 401, 401]
    assert 429 in codes[4:]


def test_me_recovers_csrf_after_reload(login):
    s = login("ana.one")
    me = s.get("/auth/me").json()
    assert me["csrf_token"] == s.csrf and me["units"] == ["U01", "U02", "U05"] and me["llm_mode"] == "mock"


def test_state_change_without_csrf_is_refused(login):
    s = login("ana.one")
    res = s.client.post(
        "/api/v1/assistant/jobs", json={"unit_id": "U01", "language": "en", "question": "What is the readiness forecast?"}
    )
    assert res.status_code == 403 and res.json()["title"] == "csrf_failed"


def test_unauthenticated_requests_get_401(app):
    from fastapi.testclient import TestClient

    application, _ = app
    res = TestClient(application).get("/api/v1/units")
    assert res.status_code == 401 and res.json()["title"] == "unauthenticated"


def test_logout_revokes_only_this_session(login):
    first, second = login("ana.two"), login("ana.two")
    assert first.post("/auth/logout").status_code == 204
    assert first.get("/units").status_code == 401
    assert second.get("/units").status_code == 200


def test_forced_password_change(login):
    s = login("new.user")
    other = login("new.user")
    assert s.get("/units").json()["title"] == "password_change_required"
    weak = s.post("/auth/password", json={"current_password": PASSWORD, "new_password": "short"})
    assert weak.status_code == 422
    weak2 = s.post("/auth/password", json={"current_password": PASSWORD, "new_password": "new.user-is-my-pass"})
    assert weak2.status_code == 422 and weak2.json()["title"] == "weak_password"
    ok = s.post("/auth/password", json={"current_password": PASSWORD, "new_password": "Tangerine-Sky-4417"})
    assert ok.status_code == 204
    assert s.get("/units").status_code == 200
    assert other.get("/units").status_code == 401  # the user's other sessions are revoked


def test_units_list_is_the_assignment(login):
    assert [u["unit_id"] for u in login("ana.three").get("/units").json()] == ["U03"]
    assert [u["unit_id"] for u in login("lead.one").get("/units").json()] == ["U01"]
    assert login("adm.one").get("/units").json() == []


def test_unassigned_unit_looks_like_a_missing_unit(login):
    s = login("ana.three")
    a = s.get("/units/U01/readiness")
    b = s.get("/units/U77/readiness")
    assert a.status_code == b.status_code == 404
    assert a.json()["title"] == b.json()["title"] == "unit_not_found"


def test_readiness_series_and_quality(login):
    body = login("ana.one").get("/units/U01/readiness").json()
    assert body["as_of"] == "2026-10" and len(body["series"]) == 60
    point = body["series"][-1]
    assert 0 <= point["readiness_pct"] <= 100 and point["ready_assets"] <= point["assigned_assets"]
    assert set(body["quality"]) == {"readiness", "budget", "maintenance", "personnel"}


def test_context_series(login):
    body = login("ana.one").get("/units/U01/context").json()
    assert len(body["series"]) == 24
    assert all(p["staffing_pct"] is not None for p in body["series"])


def test_validation_errors_are_problems_without_echo(login):
    s = login("ana.one")
    res = s.post("/assistant/jobs", json={"unit_id": "U01", "language": "fr", "question": "x"})
    assert res.status_code == 422 and res.json()["title"] == "validation_error"
    too_long = s.post("/assistant/jobs", json={"unit_id": "U01", "language": "en", "question": "q" * 1001})
    assert too_long.json()["title"] == "input_too_long"
