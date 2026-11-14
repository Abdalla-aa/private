"""E2E-FR01..FR11 and NFR-03/NFR-08 through the browser (architecture traceability table, Section A)."""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import time
from pathlib import Path

from playwright.sync_api import Page, expect

ROOT = Path(__file__).resolve().parents[1]
AXE = ROOT / "frontend" / "node_modules" / "axe-core" / "axe.min.js"


def wait_job(api_session, job_id: str, timeout_s: float = 60) -> dict:  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        job = api_session.get(f"/assistant/jobs/{job_id}").json()
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.5)
    raise AssertionError(f"job {job_id} still active after {timeout_s} s")


def ask(page: Page, base_url: str, question: str, *, unit: str = "U01", language: str | None = None) -> None:
    page.goto(f"{base_url}/assistant?unit={unit}")
    if language == "ar":
        page.get_by_role("button", name="العربية", exact=True).first.click()
    page.locator("#ask-question").fill(question)
    page.locator("form button[type=submit]").click()


# ------------------------------------------------------------------ FR-01 sign-in, roles, forced password change
def test_fr01_wrong_password_is_refused(page: Page, base_url: str, accounts) -> None:  # type: ignore[no-untyped-def]
    page.goto(f"{base_url}/")
    page.get_by_label("Username").fill("analyst.a")
    page.get_by_label("Password").fill("definitely-not-it")
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("alert")).to_have_text("That username and password do not match an active account.")


def test_fr01_admin_set_password_must_be_changed(page: Page, base_url: str, api, unique: str, shot) -> None:  # type: ignore[no-untyped-def]
    admin = api("admin")
    username, initial = f"e2e.u{unique}", f"Initial-Pass-{unique}-Xy9"
    created = admin.send(
        "POST", "/admin/users", {"username": username, "role": "analyst", "initial_password": initial, "units": ["U02"]}
    )
    assert created.status_code == 201, created.text
    assert created.json()["must_change_password"] is True

    page.goto(f"{base_url}/")
    page.get_by_label("Username").fill(username)
    page.get_by_label("Password").fill(initial)
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("heading", name="Choose a new password")).to_be_visible()
    page.get_by_label("Current password").fill(initial)
    page.get_by_label("New password", exact=True).fill(f"my-{username}-secret")
    page.get_by_label("Repeat the new password").fill(f"my-{username}-secret")
    page.get_by_role("button", name="Save password").click()
    expect(page.get_by_role("alert")).to_contain_text("cannot contain your username")
    page.get_by_label("New password", exact=True).fill(f"Tangerine-Sky-{unique}")
    page.get_by_label("Repeat the new password").fill(f"Tangerine-Sky-{unique}")
    page.get_by_role("button", name="Save password").click()
    expect(page.get_by_role("heading", name="Unit 02")).to_be_visible()
    assert page.url.endswith("/units/U02")
    shot(page, "fr01-after-password-change")


def test_fr01_leader_cannot_open_the_assistant(page: Page, base_url: str, sign_in) -> None:  # type: ignore[no-untyped-def]
    sign_in(page, "leader", path="/assistant")
    expect(page.get_by_role("heading", level=1)).to_have_text(re.compile(r"Unit \d\d"))
    assert "/assistant" not in page.url
    expect(page.get_by_role("link", name="Ask the assistant")).to_have_count(0)


# ------------------------------------------------------------------ FR-02 ingestion quality report
def test_fr02_admin_sees_the_quality_and_distribution_report(page: Page, base_url: str, sign_in, shot) -> None:  # type: ignore[no-untyped-def]
    sign_in(page, "admin")
    expect(page.get_by_role("heading", name="Data quality", level=1)).to_be_visible()
    assert page.url.endswith("/operations")
    sources = page.get_by_role("table").first
    for name in ("Readiness", "Budget", "Maintenance", "Personnel"):
        expect(sources).to_contain_text(name)
    # the generator injects six invalid rows; each is quarantined with its reason code
    for code in (
        "unknown_unit",
        "ready_exceeds_assigned",
        "wrong_currency",
        "invalid_month",
        "negative_count",
        "trained_exceeds_assigned",
    ):
        expect(page.get_by_text(code, exact=True)).to_be_visible()
    expect(page.get_by_text("PSI is shown as a diagnostic. No alert is attached to it.")).to_be_visible()
    shot(page, "fr02-data-quality", evidence=True)


# ------------------------------------------------------------------ FR-03 / FR-04 readiness and forecasts
def test_fr03_fr04_readiness_history_and_forecast_views(page: Page, base_url: str, sign_in, shot) -> None:  # type: ignore[no-untyped-def]
    sign_in(page, "analyst.a")
    expect(page.get_by_role("heading", name="Unit 01")).to_be_visible()
    expect(page.locator(".unit-summary")).to_contain_text("Readiness in October 2026")
    expect(page.locator("[data-testid=forecast-chart] svg .recharts-line-curve").first).to_be_visible()
    expect(page.get_by_test_id("flags")).to_contain_text("April 2027")  # 6-month view ends in April 2027
    page.get_by_role("button", name="12 months").click()
    expect(page.get_by_test_id("flags")).to_contain_text("October 2027")
    page.get_by_role("button", name="Show the forecast as a table").click()
    table = page.get_by_role("table", name="Monthly forecast with the 80% interval")
    expect(table.locator("tbody tr")).to_have_count(12)
    page.get_by_text("How this forecast was made").click()
    expect(page.locator(".provenance dl")).to_contain_text("auto-cv-v2")
    expect(page.locator(".provenance dl")).to_contain_text(re.compile(r"FC-U01-2026-10@[0-9a-f]{8}"))
    shot(page, "fr04-unit-forecast-12m", evidence=True)
    # an unassigned unit is never shown (the API answers 404 for it)
    page.goto(f"{base_url}/units/U20")
    expect(page.get_by_role("heading", name="Unit 01")).to_be_visible()


# ------------------------------------------------------------------ FR-05 threshold flags
def test_fr05_interval_below_threshold_flag(page: Page, base_url: str, sign_in, api, shot) -> None:  # type: ignore[no-untyped-def]
    analyst, admin = api("analyst.a"), api("admin")
    fc = analyst.get("/units/U35/forecast?horizon=6").json()
    threshold = math.ceil(max(p["p90"] for p in fc["points"])) + 3
    assert admin.send("PUT", "/admin/thresholds", {"unit_id": "U35", "threshold_pct": threshold}).status_code == 200
    try:
        sign_in(page, "analyst.a", path="/units/U35")
        flags = page.get_by_test_id("flags")
        expect(flags).to_contain_text(f"The whole 80% interval is below the {threshold}% threshold by April 2027.")
        expect(page.locator(".recharts-reference-line").first).to_be_visible()
        shot(page, "fr05-threshold-flag", evidence=True)
    finally:
        admin.send("PUT", "/admin/thresholds", {"unit_id": "U35", "threshold_pct": 65.0})


# ------------------------------------------------------------------ FR-06 assistant
def test_fr06_english_answer_is_checked_cited_and_labelled(page: Page, base_url: str, sign_in, shot) -> None:  # type: ignore[no-untyped-def]
    sign_in(page, "analyst.a")
    ask(page, base_url, "What is the readiness forecast for the next 6 months and is it below the threshold?")
    expect(page.get_by_test_id("job-progress")).to_be_visible()
    answer = page.get_by_test_id("answer")
    expect(answer).to_be_visible(timeout=45_000)
    expect(answer.locator(".answer-label")).to_have_text(
        re.compile(r"(mock model \(no AI\)|AI-generated draft) - review required")
    )
    expect(answer).to_contain_text("8 of 8 checks passed")
    answer.locator(".claims .cite").first.click()
    drawer = page.get_by_role("dialog")
    expect(drawer).to_contain_text(re.compile(r"(FC|E\d+|D\d+)"))
    expect(drawer.locator("code")).to_have_text(re.compile(r"^(FC-|EV-|DOC-)"))
    shot(page, "fr06-answer-evidence", evidence=True, full_page=False)
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)


def test_fr06_arabic_answer_renders_right_to_left(page: Page, base_url: str, sign_in, shot) -> None:  # type: ignore[no-untyped-def]
    sign_in(page, "analyst.a")
    page.get_by_role("button", name="Switch to Arabic").click()
    expect(page.locator("html")).to_have_attribute("dir", "rtl")
    page.goto(f"{base_url}/assistant?unit=U02")
    page.locator("#ask-question").fill("ما توقع الجاهزية للأشهر الستة القادمة وهل ينخفض عن الحد الأدنى؟")
    page.locator("form button[type=submit]").click()
    answer = page.get_by_test_id("answer")
    expect(answer).to_be_visible(timeout=45_000)
    summary = answer.locator(".answer-summary")
    expect(summary).to_contain_text(re.compile("[؀-ۿ]"))
    assert summary.evaluate("el => getComputedStyle(el).direction") == "rtl"
    shot(page, "fr06-arabic-answer", evidence=True)
    page.get_by_role("button", name="التبديل إلى الإنجليزية").click()


def test_fr06_unsupported_question_gets_insufficient_evidence(page: Page, base_url: str, sign_in) -> None:  # type: ignore[no-untyped-def]
    sign_in(page, "analyst.a")
    ask(page, base_url, "Why did readiness drop and who is to blame for it?")
    expect(page.get_by_role("heading", name="Not enough evidence to answer")).to_be_visible(timeout=45_000)
    expect(page.locator(".claims")).to_have_count(0)


def test_fr06_queued_question_can_be_cancelled(page: Page, base_url: str, sign_in, api) -> None:  # type: ignore[no-untyped-def]
    sign_in(page, "analyst.a")
    page.goto(f"{base_url}/assistant?unit=U01")
    page.locator("#ask-question").fill("Summarise the maintenance backlog for this unit.")
    # occupy both worker slots (one active job per user, so two other analysts) to keep the next job waiting
    fillers = [(api("analyst.b"), "U02"), (api("analyst.c"), "U20")]
    jobs = []
    for session, unit in fillers:
        res = session.send(
            "POST", "/assistant/jobs", {"unit_id": unit, "language": "en", "question": "Readiness forecast please"}
        )
        assert res.status_code == 202, res.text
        jobs.append((session, res.json()["job_id"]))
    page.locator("form button[type=submit]").click()
    expect(page.get_by_text(re.compile(r"Waiting in the queue, position [2-4] of 4\."))).to_be_visible()
    page.get_by_role("button", name="Cancel question").click()
    expect(page.get_by_text("Question cancelled.")).to_be_visible()
    for session, job_id in jobs:
        assert wait_job(session, job_id)["status"] == "succeeded"


# ------------------------------------------------------------------ FR-07 briefs and four-eyes approval
def test_fr07_assistant_brief_needs_a_second_analyst(page: Page, base_url: str, sign_in, new_page, unique: str, shot) -> None:  # type: ignore[no-untyped-def]
    sign_in(page, "analyst.a")
    ask(page, base_url, "What is the readiness forecast for the next 6 months?")
    expect(page.get_by_test_id("answer")).to_be_visible(timeout=45_000)
    page.get_by_role("button", name="Start a brief from this answer").click()
    page.get_by_label("Brief title").fill(f"U01 outlook e2e {unique}")
    page.get_by_role("button", name="Create draft").click()
    page.wait_for_url("**/briefs/**")
    brief_url = page.url
    expect(page.get_by_test_id("approval-blocked")).to_contain_text("a different analyst must approve it")
    page.get_by_role("tab", name="Preview").click()
    expect(page.get_by_test_id("brief-preview")).to_contain_text("review required")
    page.get_by_test_id("brief-preview").locator("button.cite").first.click()
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    shot(page, "fr07-author-blocked", evidence=True)

    reviewer = new_page()
    sign_in(reviewer, "analyst.b", path=brief_url.replace(base_url, ""))
    reviewer.get_by_role("button", name="Approve revision 1").click()
    expect(reviewer.locator(".note.ok")).to_have_text("Approved by analyst.b")
    shot(reviewer, "fr07-reviewer-approved", evidence=True)

    leader = new_page()
    sign_in(leader, "leader", path="/briefs")
    expect(leader.get_by_test_id("brief-list")).to_contain_text(f"U01 outlook e2e {unique}")
    leader.get_by_role("link", name=f"U01 outlook e2e {unique}").click()
    expect(leader.get_by_text("This is the last approved revision.")).to_be_visible()
    expect(leader.get_by_role("textbox")).to_have_count(0)


def test_fr07_template_brief_without_ai(page: Page, base_url: str, sign_in, unique: str) -> None:  # type: ignore[no-untyped-def]
    sign_in(page, "analyst.a", path="/briefs")
    page.get_by_role("button", name="New brief from the template").click()
    page.get_by_label("Title").fill(f"Template brief {unique}")
    page.get_by_role("button", name="Create draft").click()
    page.wait_for_url("**/briefs/**")
    expect(page.locator(".brief-title-row")).to_contain_text("Template")
    expect(page.locator("#brief-body")).to_have_value(re.compile(r"Template draft \(no AI\)"))
    page.locator("#brief-body").fill(f"Edited template brief {unique}.")
    page.get_by_role("button", name="Save as revision 2").click()
    expect(page.locator(".brief-title-row")).to_contain_text("Revision 2")


# ------------------------------------------------------------------ FR-09 feedback and triage
def test_fr09_report_a_wrong_answer_and_triage_it(page: Page, base_url: str, sign_in, api, unique: str) -> None:  # type: ignore[no-untyped-def]
    sign_in(page, "analyst.a")
    ask(page, base_url, "What is the readiness forecast for the next 3 months?")
    expect(page.get_by_test_id("answer")).to_be_visible(timeout=45_000)
    page.get_by_role("button", name="Report a problem").click()
    page.get_by_label("A citation does not support its statement").check()
    comment = f"e2e {unique}: E2 is from another month"
    page.get_by_label("Details (optional)").fill(comment)
    page.get_by_role("button", name="Send report").click()
    expect(page.get_by_text("Report sent. An administrator will review it.")).to_be_visible()

    admin = api("admin")
    item = next(f for f in admin.get("/admin/feedback?status=new").json() if f["comment"] == comment)
    assert item["category"] == "wrong_citation"
    triaged = admin.send(
        "PATCH",
        f"/admin/feedback/{item['feedback_id']}",
        {"triage_status": "regression_case", "note": "sanitised: citation month mismatch"},
    )
    assert triaged.status_code == 200 and triaged.json()["triage_status"] == "regression_case"


# ------------------------------------------------------------------ FR-10 administration (CLI over the admin API)
def test_fr10_admin_cli_users_thresholds_and_audit(base_url: str, accounts, api, unique: str) -> None:  # type: ignore[no-untyped-def]
    env = dict(
        os.environ,
        RFA_API_URL=base_url,
        RFA_API_VERIFY_TLS="false",
        RFA_ADMIN_USER="admin",
        RFA_ADMIN_PASSWORD=accounts["admin"],
    )
    rfa = str(ROOT / "backend" / ".venv" / "bin" / "rfa")
    users = json.loads(subprocess.run([rfa, "admin", "users"], env=env, capture_output=True, text=True, check=True).stdout)
    assert {"analyst.a", "leader", "admin"} <= {u["username"] for u in users}
    threshold = json.loads(
        subprocess.run(
            [rfa, "admin", "set-threshold", "--unit", "U12", "--value", "66.5"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    assert threshold["unit_id"] == "U12" and threshold["threshold_pct"] == 66.5
    admin = api("admin")
    target = next(u for u in users if u["username"] == "analyst.c")
    assigned = admin.send("PUT", f"/admin/users/{target['user_id']}/assignments", {"unit_ids": ["U20", "U21"]})
    assert assigned.status_code == 200 and assigned.json()["units"] == ["U20", "U21"]
    admin.send("PUT", f"/admin/users/{target['user_id']}/assignments", {"unit_ids": ["U20"]})
    audit = json.loads(subprocess.run([rfa, "admin", "audit"], env=env, capture_output=True, text=True, check=True).stdout)
    actions = {a["action"] for a in audit}
    assert {"admin.threshold", "admin.assignments", "auth.login"} <= actions
    assert all(re.fullmatch(r"u_[0-9a-f]{16}|anonymous|system:[a-z]+", a["actor_ref"]) for a in audit), (
        "audit holds pseudonyms only"
    )
    admin.send("PUT", "/admin/thresholds", {"unit_id": "U12", "threshold_pct": 65.0})


# ------------------------------------------------------------------ FR-11 delete my questions and answers
def test_fr11_delete_my_questions_and_answers(page: Page, base_url: str, sign_in, api) -> None:  # type: ignore[no-untyped-def]
    analyst = api("analyst.c")
    res = analyst.send(
        "POST", "/assistant/jobs", {"unit_id": "U20", "language": "en", "question": "Readiness forecast for U20"}
    )
    job_id = res.json()["job_id"]
    wait_job(analyst, job_id)
    sign_in(page, "analyst.c", path="/assistant")
    expect(page.locator(".history li").first).to_be_visible()
    page.get_by_role("button", name="Delete my questions and answers").click()
    dialog = page.get_by_role("alertdialog")
    expect(dialog).to_contain_text("stay deleted after a backup restore")
    dialog.get_by_role("button", name="Delete them").click()
    expect(page.locator(".note.ok")).to_contain_text(re.compile(r"Deleted \d+ questions?"))
    expect(page.get_by_text("Questions you ask appear here.")).to_be_visible()
    assert analyst.get(f"/assistant/jobs/{job_id}").status_code == 404


# ------------------------------------------------------------------ NFR-08 Arabic, right to left
def test_nfr08_arabic_layout_is_mirrored(page: Page, base_url: str, sign_in, shot) -> None:  # type: ignore[no-untyped-def]
    sign_in(page, "analyst.a")
    page.get_by_role("button", name="Switch to Arabic").click()
    expect(page.locator("html")).to_have_attribute("dir", "rtl")
    expect(page.locator("html")).to_have_attribute("lang", "ar")
    expect(page.get_by_role("button", name="6 أشهر")).to_be_visible()
    rail = page.locator("nav.rail").bounding_box()
    main = page.locator("main").bounding_box()
    assert rail and main and rail["x"] > main["x"], "the navigation rail sits on the right in Arabic"
    ticks = page.locator(".recharts-xAxis-tick-labels .recharts-cartesian-axis-tick-value")
    expect(ticks.first).to_be_visible()
    labelled = sorted(((t.bounding_box() or {"x": 0})["x"], (t.text_content() or "").strip()) for t in ticks.all())
    assert labelled[0][1].endswith("27") and labelled[-1][1].endswith("24"), f"time runs right to left: {labelled}"
    shot(page, "nfr08-unit-arabic", evidence=True)
    page.goto(f"{base_url}/briefs")
    expect(page.get_by_role("heading", name="الموجزات")).to_be_visible()
    shot(page, "nfr08-briefs-arabic", evidence=True)
    page.get_by_role("button", name="التبديل إلى الإنجليزية").click()


# ------------------------------------------------------------------ NFR-03 session and request protections
def test_nfr03_cookie_flags_csrf_and_headers(page: Page, context, base_url: str, sign_in) -> None:  # type: ignore[no-untyped-def]
    response = page.goto(f"{base_url}/")
    assert response is not None
    headers = response.headers
    assert (
        "default-src 'self'" in headers["content-security-policy"]
        and "frame-ancestors 'none'" in headers["content-security-policy"]
    )
    assert headers["strict-transport-security"].startswith("max-age=")
    sign_in(page, "analyst.a")
    cookie = next(c for c in context.cookies() if c["name"] == "rfa_session")
    assert cookie["httpOnly"] and cookie["secure"] and cookie["sameSite"] == "Strict"
    status = page.evaluate(
        """async () => {
            const r = await fetch('/api/v1/assistant/jobs', {method: 'POST', headers: {'Content-Type': 'application/json'},
              body: JSON.stringify({unit_id: 'U01', language: 'en', question: 'forecast?'})});
            return [r.status, (await r.json()).title];
        }"""
    )
    assert status == [403, "csrf_failed"]


# ------------------------------------------------------------------ accessibility (axe-core, WCAG 2.1 A/AA rules)
def test_accessibility_has_no_serious_violations(browser, base_url: str, accounts) -> None:  # type: ignore[no-untyped-def]
    ctx = browser.new_context(ignore_https_errors=True, bypass_csp=True, viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    report = {}
    try:

        def audit(name: str) -> None:
            page.add_script_tag(path=str(AXE))
            violations = page.evaluate(
                """async () => (await axe.run(document, {runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']}))
                    .violations.map(v => ({id: v.id, impact: v.impact, nodes: v.nodes.length, help: v.help}))"""
            )
            report[name] = violations

        page.goto(f"{base_url}/")
        page.get_by_label("Username").wait_for()
        audit("sign-in")
        page.get_by_label("Username").fill("analyst.a")
        page.get_by_label("Password").fill(accounts["analyst.a"])
        page.get_by_role("button", name="Sign in").click()
        page.locator("[data-testid=forecast-chart] svg").wait_for()
        audit("unit-en")
        page.goto(f"{base_url}/assistant?unit=U01")
        page.locator("#ask-question").wait_for()
        audit("assistant-en")
        page.goto(f"{base_url}/briefs")
        page.get_by_test_id("brief-list").wait_for()
        audit("briefs-en")
        page.get_by_role("button", name="Switch to Arabic").click()
        page.goto(f"{base_url}/units/U01")
        page.locator("[data-testid=forecast-chart] svg").wait_for()
        audit("unit-ar")
        page.get_by_role("button", name="التبديل إلى الإنجليزية").click()
    finally:
        ctx.close()
    out = ROOT / "eval" / "results" / "e2e"
    out.mkdir(parents=True, exist_ok=True)
    (out / "axe-report.json").write_text(json.dumps(report, indent=2))
    serious = {name: [v for v in vs if v["impact"] in ("serious", "critical")] for name, vs in report.items()}
    assert not any(serious.values()), json.dumps(serious, indent=2)
