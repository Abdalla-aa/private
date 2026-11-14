"""FR-07: briefs from jobs and templates, frozen evidence, edits with optimistic locking, four-eyes approval in the
service and in the database (IT-FOUREYES), and the leader view."""

import psycopg
import pytest

pytestmark = pytest.mark.integration


@pytest.fixture
def ai_brief(login, worker):
    author = login("ana.one")
    job = author.post("/assistant/jobs", json={"unit_id": "U01", "language": "en",
                                               "question": "Readiness forecast and maintenance backlog for U01"})
    worker.drain()
    res = author.post("/briefs", json={"unit_id": "U01", "title": "U01 readiness outlook",
                                       "source_job_id": job.json()["job_id"]})
    assert res.status_code == 201, res.text
    return author, res.json()


def test_ai_brief_freezes_its_evidence(ai_brief):
    _, brief = ai_brief
    assert brief["ai_sourced"] is True and brief["status"] == "draft" and brief["revision_no"] == 1
    aliases = {e["alias"] for e in brief["frozen_evidence"]}
    assert "FC" in aliases and "E1" in aliases
    assert "[FC]" in brief["body_markdown"] and "review required" in brief["body_markdown"]


def test_author_cannot_approve_but_a_second_analyst_can(ai_brief, login):
    author, brief = ai_brief
    own = author.post(f"/briefs/{brief['brief_id']}/transitions", json={"action": "approve", "revision_no": 1})
    assert own.status_code == 403 and own.json()["title"] == "self_approval_forbidden"
    view = login("ana.two").get(f"/briefs/{brief['brief_id']}").json()
    assert view["can_approve"] is True
    ok = login("ana.two").post(f"/briefs/{brief['brief_id']}/transitions", json={"action": "approve",
                                                                                 "revision_no": 1})
    assert ok.status_code == 200 and ok.json()["approver"] == "ana.two"
    again = login("ana.two").post(f"/briefs/{brief['brief_id']}/transitions", json={"action": "approve",
                                                                                    "revision_no": 1})
    assert again.status_code == 409 and again.json()["title"] == "already_decided"


def test_reviewer_who_edits_can_no_longer_approve(ai_brief, login):
    _, brief = ai_brief
    reviewer = login("ana.two")
    edited = reviewer.send("PATCH", f"/briefs/{brief['brief_id']}", json={"body_markdown": "Edited by the reviewer."},
                           headers={"If-Match": "1"})
    assert edited.status_code == 200 and edited.json()["revision_no"] == 2
    view = reviewer.get(f"/briefs/{brief['brief_id']}").json()
    assert view["can_approve"] is False and "second analyst" in view["approval_blocked_reason"]
    refused = reviewer.post(f"/briefs/{brief['brief_id']}/transitions", json={"action": "approve", "revision_no": 2})
    assert refused.json()["title"] == "self_approval_forbidden"
    # a third analyst with the unit could approve; here: reject needs a reason
    no_reason = login("ana.one").post(f"/briefs/{brief['brief_id']}/transitions",
                                      json={"action": "reject", "revision_no": 2})
    assert no_reason.status_code == 422 and no_reason.json()["title"] == "reason_required"


def test_stale_if_match_is_a_conflict(ai_brief):
    author, brief = ai_brief
    first = author.send("PATCH", f"/briefs/{brief['brief_id']}", json={"body_markdown": "v2"},
                        headers={"If-Match": "1"})
    assert first.status_code == 200
    stale = author.send("PATCH", f"/briefs/{brief['brief_id']}", json={"body_markdown": "v2 again"},
                        headers={"If-Match": "1"})
    assert stale.status_code == 409 and stale.json()["title"] == "revision_conflict"
    missing = author.send("PATCH", f"/briefs/{brief['brief_id']}", json={"body_markdown": "no header"})
    assert missing.status_code == 409


def test_database_trigger_blocks_self_approval_even_through_sql(ai_brief, users, pg_database):
    _, brief = ai_brief
    from rfa.config import get_settings

    with psycopg.connect(get_settings().dsn("api")) as conn:
        conn.execute("SELECT set_config('rfa.unit_ids', 'U01', false)")
        with pytest.raises(psycopg.Error) as err:
            conn.execute("INSERT INTO brief_transition (brief_id, revision_no, unit_id, action, approver_id) "
                         "VALUES (%s, 1, 'U01', 'approve', %s)", (brief["brief_id"], users["ana.one"]))
        assert err.value.sqlstate == "RF001"


def test_revisions_are_append_only_for_the_api_role(ai_brief):
    _, brief = ai_brief
    from rfa.config import get_settings

    with psycopg.connect(get_settings().dsn("api")) as conn:
        conn.execute("SELECT set_config('rfa.unit_ids', 'U01', false)")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE brief_revision SET body_markdown = 'rewritten' WHERE brief_id = %s",
                         (brief["brief_id"],))


def test_leader_sees_only_the_last_approved_revision(ai_brief, login):
    author, brief = ai_brief
    leader = login("lead.one")
    assert leader.get(f"/briefs/{brief['brief_id']}").status_code == 404   # drafts are invisible to leaders
    login("ana.two").post(f"/briefs/{brief['brief_id']}/transitions", json={"action": "approve", "revision_no": 1})
    approved = leader.get(f"/briefs/{brief['brief_id']}").json()
    assert approved["revision_no"] == 1 and approved["status"] == "approved" and approved["revisions"] == []
    author.send("PATCH", f"/briefs/{brief['brief_id']}", json={"body_markdown": "A new draft after approval."},
                headers={"If-Match": "1"})
    still = leader.get(f"/briefs/{brief['brief_id']}").json()
    assert still["revision_no"] == 1 and "A new draft" not in still["body_markdown"]
    listed = [b["brief_id"] for b in leader.get("/briefs").json()["items"]]
    assert brief["brief_id"] in listed
    assert leader.get(f"/briefs/{brief['brief_id']}/revisions/2/evidence").status_code == 404
    assert leader.get(f"/briefs/{brief['brief_id']}/revisions/1/evidence").status_code == 200


def test_template_brief_without_ai(login):
    s = login("ana.one")
    res = s.post("/briefs", json={"unit_id": "U02", "title": "U02 template brief"})
    assert res.status_code == 201
    brief = res.json()
    assert brief["ai_sourced"] is False and "Template draft (no AI)" in brief["body_markdown"]
    assert brief["can_approve"] is True    # four-eyes applies to AI-assisted briefs (FR-07)
    assert {e["alias"] for e in brief["frozen_evidence"]} >= {"FC", "E1"}


def test_autosave_does_not_create_a_revision(ai_brief):
    author, brief = ai_brief
    assert author.send("PUT", f"/briefs/{brief['brief_id']}/autosave",
                       json={"body_markdown": "work in progress"}).status_code == 204
    view = author.get(f"/briefs/{brief['brief_id']}").json()
    assert view["autosave_body"] == "work in progress" and view["current_revision_no"] == 1


def test_brief_in_another_unit_is_invisible(ai_brief, login):
    _, brief = ai_brief
    assert login("ana.three").get(f"/briefs/{brief['brief_id']}").status_code == 404
    assert login("ana.three").get("/briefs/not-a-uuid").status_code == 404


def test_evidence_endpoint_respects_scope(login):
    s = login("ana.one")
    card = s.get("/evidence/EV-RDY-U01-2026-10@v1")
    assert card.status_code == 200 and card.json()["unit_id"] == "U01"
    assert login("ana.three").get("/evidence/EV-RDY-U01-2026-10@v1").status_code == 404
    assert login("lead.one").get("/evidence/EV-RDY-U01-2026-10@v1").status_code == 403
    assert s.get("/evidence/DOC-PLN-004#c1@v1".replace("#", "%23")).status_code == 200
