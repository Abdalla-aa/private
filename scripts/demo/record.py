"""Record the RFA demonstration: drives the running stack with Playwright and saves captioned frames.

Usage, with the stack up and the demo accounts created (`make up seed demo-users`):

    RFA_DEMO_URL=https://localhost:8443 backend/.venv/bin/python scripts/demo/record.py
    python3 scripts/demo/compose.py        # needs ffmpeg and Pillow; writes .dev/demo/rfa-demo.mp4

Output: .dev/demo/frames/*.jpg and frames.json. The recording changes the stack's data (questions, a brief,
feedback, a deletion) and resets Unit 35's threshold to 65% at the end; use a stack you can reset.
The results panel near the end quotes the committed results in eval/results/.
"""

from __future__ import annotations

import html
import json
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import Page, expect, sync_playwright

REPO = Path(__file__).resolve().parents[2]
HERE = REPO / ".dev" / "demo"
FRAMES = HERE / "frames"
CARDS = HERE / "cards"
FONTS = REPO / "frontend" / "node_modules" / "@fontsource" / "ibm-plex-sans" / "files"
BASE = os.environ.get("RFA_DEMO_URL", "https://localhost:8443")
PORT = urlparse(BASE).port or 443
PROJECT = os.environ.get("COMPOSE_PROJECT_NAME", "rfa")
VIEW = {"width": 1600, "height": 800}
SCALE = 1.2

ACCOUNTS = {}
for line in (REPO / "secrets" / "demo-accounts.txt").read_text().splitlines():
    parts = line.split()
    if len(parts) >= 3:
        ACCOUNTS[parts[0]] = parts[2]

CLI_ENV = dict(
    os.environ,
    RFA_API_URL=BASE,
    RFA_API_VERIFY_TLS="false",
    RFA_ADMIN_USER="admin",
    RFA_ADMIN_PASSWORD=ACCOUNTS["admin"],
)
RFA = str(REPO / "backend" / ".venv" / "bin" / "rfa")

CURSOR_JS = r"""
(() => {
  const install = () => {
    if (document.getElementById('__demo_cursor')) return;
    const c = document.createElement('div');
    c.id = '__demo_cursor';
    c.style.cssText = 'position:fixed;left:0;top:0;width:26px;height:26px;z-index:2147483647;pointer-events:none;transform:translate(-200px,-200px)';
    c.innerHTML = '<svg width="26" height="26" viewBox="0 0 24 24"><path d="M4 2.5 L4 19.5 L8.4 15.4 L11.4 21.8 L14.1 20.6 L11.2 14.4 L17.2 14.4 Z" fill="#1d2b3a" stroke="#ffffff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    const ring = document.createElement('div');
    ring.id = '__demo_ring';
    ring.style.cssText = 'position:fixed;left:-20px;top:-20px;width:40px;height:40px;border-radius:50%;border:3px solid rgba(47,111,143,0.9);background:rgba(47,111,143,0.15);z-index:2147483646;pointer-events:none;opacity:0;transform:translate(-200px,-200px)';
    document.documentElement.appendChild(ring);
    document.documentElement.appendChild(c);
    const pos = (e) => {
      c.style.transform = `translate(${e.clientX - 3}px, ${e.clientY - 2}px)`;
      ring.style.transform = `translate(${e.clientX}px, ${e.clientY}px)`;
    };
    window.addEventListener('mousemove', pos, true);
    window.addEventListener('mousedown', (e) => { pos(e); ring.style.opacity = '1'; }, true);
    window.addEventListener('mouseup', () => { setTimeout(() => { ring.style.opacity = '0'; }, 220); }, true);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install); else install();
})();
"""

FONT_CSS = f"""
@font-face {{ font-family: Plex; font-weight: 400; src: url('file://{FONTS}/ibm-plex-sans-latin-400-normal.woff'); }}
@font-face {{ font-family: Plex; font-weight: 500; src: url('file://{FONTS}/ibm-plex-sans-latin-500-normal.woff'); }}
@font-face {{ font-family: Plex; font-weight: 600; src: url('file://{FONTS}/ibm-plex-sans-latin-600-normal.woff'); }}
"""


class Recorder:
    def __init__(self) -> None:
        if FRAMES.exists():
            shutil.rmtree(FRAMES)
        FRAMES.mkdir(parents=True)
        CARDS.mkdir(exist_ok=True)
        self.frames: list[dict] = []
        self.scene = 0
        self.label = ""
        self.caption = ""
        self.mouse: dict[int, tuple[float, float]] = {}

    def start(self, label: str, caption: str) -> None:
        self.scene += 1
        self.label, self.caption = label, caption
        print(f"scene {self.scene}: {label}", flush=True)

    def say(self, caption: str) -> None:
        self.caption = caption

    def snap(self, page: Page, hold: float, *, full: bool = False) -> None:
        path = FRAMES / f"{len(self.frames):05d}.jpg"
        page.screenshot(path=str(path), type="jpeg", quality=92)
        self.frames.append(
            {
                "scene": self.scene,
                "file": path.name,
                "hold": round(hold, 3),
                "label": self.label,
                "caption": self.caption,
                "full": full,
            }
        )

    def hold(self, page: Page, seconds: float) -> None:
        self.snap(page, seconds)

    # --- pointer -------------------------------------------------------------------------------
    def glide(self, page: Page, x: float, y: float, frames: int = 9) -> None:
        x0, y0 = self.mouse.get(id(page), (VIEW["width"] * 0.55, VIEW["height"] * 0.6))
        dist = math.hypot(x - x0, y - y0)
        frames = max(3, min(frames, int(dist / 60) + 3))
        for i in range(1, frames + 1):
            t = i / frames
            e = t * t * (3 - 2 * t)
            page.mouse.move(x0 + (x - x0) * e, y0 + (y - y0) * e)
            self.snap(page, 1 / 20)
        self.mouse[id(page)] = (x, y)

    def park(self, page: Page, x: float, y: float) -> None:
        page.mouse.move(x, y)
        self.mouse[id(page)] = (x, y)

    def center(self, locator) -> tuple[float, float]:  # type: ignore[no-untyped-def]
        locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        assert box, "element has no box"
        return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    def point(self, page: Page, locator, after: float = 0.6) -> None:  # type: ignore[no-untyped-def]
        x, y = self.center(locator)
        self.glide(page, x, y)
        self.snap(page, after)

    def click(self, page: Page, locator, after: float = 0.5, settle: float = 0.35) -> None:  # type: ignore[no-untyped-def]
        x, y = self.center(locator)
        self.glide(page, x, y)
        page.mouse.down()
        self.snap(page, 0.15)
        page.mouse.up()
        time.sleep(settle)
        self.snap(page, after)

    def type(self, page: Page, locator, text: str, chunk: int = 2, per: float = 0.06, clear: bool = False) -> None:  # type: ignore[no-untyped-def]
        self.click(page, locator, after=0.25, settle=0.1)
        if clear:
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
            self.snap(page, 0.15)
        for i in range(0, len(text), chunk):
            page.keyboard.type(text[i : i + chunk])
            self.snap(page, per)
        self.snap(page, 0.5)

    def scroll(self, page: Page, dy: float, steps: int = 8) -> None:
        for _ in range(steps):
            page.mouse.wheel(0, dy / steps)
            time.sleep(0.05)
            self.snap(page, 1 / 20)

    def wait_until(self, page: Page, done, timeout: float = 45, every: float = 0.4) -> None:  # type: ignore[no-untyped-def]
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            if done():
                return
            self.snap(page, every)
            time.sleep(every)
        raise AssertionError("timed out waiting on screen state")

    # --- cards ---------------------------------------------------------------------------------
    def card(self, page: Page, name: str, body: str, hold: float, *, full: bool, height: int) -> None:
        doc = CARDS / f"{name}.html"
        doc.write_text(
            "<!doctype html><html><head><meta charset='utf-8'><style>" + FONT_CSS + CARD_CSS + "</style></head>"
            f"<body class='{'full' if full else 'term'}'>{body}</body></html>"
        )
        page.set_viewport_size({"width": VIEW["width"], "height": height})
        page.goto(doc.as_uri())
        page.wait_for_timeout(400)
        self.snap(page, hold, full=full)
        page.set_viewport_size(VIEW)


CARD_CSS = """
* { box-sizing: border-box; margin: 0; }
html, body { width: 100%; height: 100%; }
body { font-family: Plex, sans-serif; color: #1d2b3a; background: #f7f8f6; }
body.full { display: flex; flex-direction: column; justify-content: center; padding: 0 140px; }
.kicker { font-size: 22px; font-weight: 500; color: #2f6f8f; margin-bottom: 18px; }
h1 { font-size: 64px; font-weight: 600; line-height: 1.08; letter-spacing: -0.01em; max-width: 1100px; }
.sub { font-size: 26px; color: #566475; margin-top: 22px; }
.rule { width: 96px; height: 4px; background: #2f6f8f; margin: 40px 0 34px; }
.note { display: inline-block; background: #eeeef8; color: #3f3f8f; border-left: 4px solid #5b5ba8;
        padding: 16px 22px; font-size: 21px; line-height: 1.45; max-width: 1050px; border-radius: 4px; }
.cols { display: grid; grid-template-columns: 1fr 1fr; gap: 56px; margin-top: 8px; }
.cols h2 { font-size: 22px; font-weight: 600; margin-bottom: 14px; color: #1f5670; }
.cols li { font-size: 20px; line-height: 1.5; margin-bottom: 8px; color: #1d2b3a; }
.cols ul { padding-left: 22px; }
body.term { display: flex; align-items: center; justify-content: center; padding: 34px 60px; }
.win { width: 100%; max-width: 1380px; background: #16212c; border-radius: 10px; overflow: hidden;
       box-shadow: 0 1px 0 #0e161e; }
.bar { background: #223142; color: #9aa7b4; font-size: 15px; padding: 10px 16px; display: flex; gap: 8px; align-items: center; }
.dot { width: 11px; height: 11px; border-radius: 50%; background: #3a4b5d; display: inline-block; }
pre { font-family: 'DejaVu Sans Mono', monospace; font-size: 17px; line-height: 1.5; color: #e6edf3;
      padding: 20px 24px 24px; white-space: pre-wrap; }
.p { color: #9cc3d6; }
.c { color: #f0f3f6; font-weight: 600; }
.ok { color: #8fd19e; }
.dim { color: #8496a8; }
.panel { width: 100%; max-width: 1380px; }
.panel table { width: 100%; border-collapse: collapse; background: #ffffff; border: 1px solid #d6dce1; border-radius: 6px; }
.panel th, .panel td { text-align: left; padding: 15px 20px; border-bottom: 1px solid #e7ebee; font-size: 20px; vertical-align: top; }
.panel th { font-weight: 600; width: 30%; color: #1d2b3a; }
.panel td { color: #1d2b3a; }
.panel td.src { font-family: 'DejaVu Sans Mono', monospace; font-size: 15px; color: #566475; width: 27%; padding-top: 18px; }
"""


def terminal(lines: list[str], title: str = "bash: ~/rfa") -> str:
    return (
        "<div class='win'><div class='bar'><span class='dot'></span><span class='dot'></span><span class='dot'></span>"
        f"&nbsp;{html.escape(title)}</div><pre>" + "\n".join(lines) + "</pre></div>"
    )


def cmd(text: str) -> str:
    return f"<span class='p'>$</span> <span class='c'>{html.escape(text)}</span>"


def run(args: list[str]) -> str:
    res = subprocess.run(args, env=CLI_ENV, capture_output=True, text=True, check=True, cwd=REPO)
    return res.stdout


def sign_in(page: Page, user: str, path: str = "/") -> None:
    page.goto(f"{BASE}{path}")
    page.get_by_label("Username").fill(user)
    page.get_by_label("Password").fill(ACCOUNTS[user])
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_load_state("networkidle")


def main() -> None:  # noqa: PLR0915 - one linear script, scene by scene
    rec = Recorder()
    with sync_playwright() as p:
        browser = p.chromium.launch()

        def context():  # type: ignore[no-untyped-def]
            ctx = browser.new_context(
                viewport=VIEW, device_scale_factor=SCALE, ignore_https_errors=True, bypass_csp=True, locale="en-GB"
            )
            ctx.add_init_script(CURSOR_JS)
            return ctx

        card_page = context().new_page()

        # 1 ---------------------------------------------------------------- title
        rec.start("", "")
        rec.card(
            card_page,
            "title",
            (
                "<div class='kicker'>Implementation demonstration · November 2026</div>"
                "<h1>RFA: AI-Enabled Strategic Readiness Forecasting and Planning Assistant</h1>"
                "<div class='sub'>Abdalla Alhammadi · individual project</div><div class='rule'></div>"
                "<div class='note'>All data is synthetic. This build has no GPU, so the assistant runs on a deterministic "
                "mock model; every screen, answer and brief it touches says so. Recorded on the running Docker Compose "
                "stack, without narration.</div>"
            ),
            9.0,
            full=True,
            height=900,
        )

        # 2 ---------------------------------------------------------------- the stack
        rec.start(
            "Deployment",
            "Six long-running containers, all healthy. Only the TLS edge publishes a port; every other network is internal.",
        )
        ps = (
            subprocess.run(
                ["docker", "compose", "-p", PROJECT, "ps", "--format", "table {{.Service}}\t{{.Status}}\t{{.Ports}}"],
                capture_output=True,
                text=True,
                check=True,
                cwd=REPO,
            )
            .stdout.rstrip()
            .splitlines()
        )
        rows = [html.escape(re.sub(r",\s*\[::\]:\d+->\d+/tcp", "", r)) for r in ps]
        smoke = (
            subprocess.run(["make", "smoke", f"PORT={PORT}"], capture_output=True, text=True, check=True, cwd=REPO)
            .stdout.strip()
            .splitlines()
        )
        passed = sum(1 for ln in smoke if ln.startswith("✓"))
        tail = [f"<span class='ok'>{html.escape(ln)}</span>" for ln in smoke[-3:] if ln.strip()]
        rec.card(
            card_page,
            "ps",
            terminal(
                [
                    cmd("docker compose ps"),
                    *rows,
                    "",
                    cmd(f"make smoke PORT={PORT} | tail -3"),
                    *tail,
                    f"<span class='dim'>({passed} checks passed)</span>",
                ]
            ),
            11.0,
            full=False,
            height=800,
        )

        # 3 ---------------------------------------------------------------- sign in
        a_ctx = context()
        a = a_ctx.new_page()
        rec.start(
            "Sign-in (FR-01)",
            "Server-side sessions with CSRF protection. A wrong password and an unknown user get the same answer.",
        )
        a.goto(f"{BASE}/")
        a.get_by_label("Username").wait_for()
        rec.park(a, 1100, 600)
        rec.hold(a, 1.5)
        rec.type(a, a.get_by_label("Username"), "analyst.a")
        rec.type(a, a.get_by_label("Password"), ACCOUNTS["analyst.a"], chunk=3, per=0.05)
        rec.click(a, a.get_by_role("button", name="Sign in"), after=0.3, settle=0.2)
        a.locator("[data-testid=forecast-chart] svg").wait_for()
        a.wait_for_timeout(700)
        rec.hold(a, 1.0)

        # 4 ---------------------------------------------------------------- forecast
        rec.start(
            "Forecasts (FR-03, FR-04)",
            "Two years of readiness, the forecast median and its 80% interval "
            "against the unit's threshold, 3, 6 or 12 months ahead.",
        )
        rec.hold(a, 3.5)
        rec.point(a, a.locator("[data-testid=forecast-chart] svg"), after=1.5)
        rec.click(a, a.get_by_role("button", name="12 months"), after=2.5, settle=0.8)
        rec.click(a, a.get_by_role("button", name="3 months"), after=2.0, settle=0.8)
        rec.click(a, a.get_by_role("button", name="6 months"), after=1.0, settle=0.8)
        rec.say(
            "Each unit's model is chosen by rolling-origin validation (auto-cv-v2). On held-out months: "
            "MAE 3.98 against 4.59 for seasonal naive, 84.3% interval coverage."
        )
        rec.click(a, a.get_by_text("How this forecast was made"), after=0.6, settle=0.4)
        rec.scroll(a, 260)
        rec.hold(a, 4.5)
        rec.click(a, a.get_by_role("button", name="Show the forecast as a table"), after=0.5, settle=0.5)
        rec.scroll(a, 360)
        rec.hold(a, 3.0)
        rec.say("Context from the budget, maintenance and personnel exports, and the data quality of each source.")
        rec.scroll(a, 900, steps=12)
        rec.hold(a, 4.0)
        a.mouse.wheel(0, -4000)
        a.wait_for_timeout(300)

        # 5 ---------------------------------------------------------------- threshold flag
        fc = a_ctx.request.get(f"{BASE}/api/v1/units/U35/forecast?horizon=6").json()
        threshold = math.ceil(max(pt["p90"] for pt in fc["points"])) + 3
        out = run([RFA, "admin", "set-threshold", "--unit", "U35", "--value", str(threshold)])
        rec.start(
            "Threshold flags (FR-05)", f"An administrator raises Unit 35's threshold to {threshold}% through the admin CLI."
        )
        rec.card(
            card_page,
            "threshold",
            terminal([cmd(f"rfa admin set-threshold --unit U35 --value {threshold}"), html.escape(out.strip())]),
            6.0,
            full=False,
            height=800,
        )
        rec.say("Flags are computed on every read, so the new threshold flags this forecast at once.")
        rec.click(a, a.locator("nav.rail").get_by_role("link", name=re.compile(r"Unit 35")), after=0.4, settle=0.9)
        expect(a.get_by_test_id("flags")).to_contain_text("below")
        rec.hold(a, 2.0)
        rec.point(a, a.get_by_test_id("flags"), after=4.0)

        # 6 ---------------------------------------------------------------- Arabic
        rec.start(
            "Arabic interface (NFR-08)",
            "Full right-to-left Arabic: the layout and the chart's time axis "
            "mirror, with Arabic plural forms and Latin digits.",
        )
        rec.click(a, a.get_by_role("button", name="Switch to Arabic"), after=0.4, settle=1.0)
        expect(a.locator("html")).to_have_attribute("dir", "rtl")
        rec.hold(a, 3.5)
        rec.point(a, a.locator("[data-testid=forecast-chart] svg"), after=2.5)
        rec.click(a, a.locator("nav.rail").get_by_role("link", name="الموجزات"), after=3.0, settle=0.9)
        rec.click(a, a.get_by_role("button", name="التبديل إلى الإنجليزية"), after=0.8, settle=0.9)

        # 7 ---------------------------------------------------------------- assistant
        rec.start(
            "Assistant (FR-06)",
            "Analysts ask in English or Arabic. A job is admitted only if it can finish within the 45 s deadline.",
        )
        rec.click(a, a.locator("nav.rail").get_by_role("link", name=re.compile(r"Unit 01")), after=0.6, settle=0.9)
        rec.click(a, a.get_by_role("link", name="Ask about this unit"), after=0.6, settle=0.9)
        a.locator("#ask-question").wait_for()
        rec.type(
            a,
            a.locator("#ask-question"),
            "What is the readiness forecast for the next 6 months and is it below the threshold?",
            chunk=3,
            per=0.045,
        )
        rec.click(a, a.locator("form button[type=submit]"), after=0.3, settle=0.2)
        answer = a.get_by_test_id("answer")
        rec.wait_until(a, lambda: answer.is_visible())
        a.wait_for_timeout(300)
        rec.say(
            "Every claim cites numbered evidence, every number must appear in it, and eight checks run "
            "before display. The label marks the mock model."
        )
        rec.hold(a, 3.0)
        rec.point(a, answer.locator(".answer-label"), after=2.5)
        rec.scroll(a, 300)
        rec.hold(a, 3.5)

        # 8 ---------------------------------------------------------------- evidence drawer and feedback
        rec.start("Evidence and feedback (FR-06, FR-09)", "A citation opens the exact evidence the model was shown.")
        rec.click(a, answer.locator(".claims .cite").first, after=0.5, settle=0.6)
        expect(a.get_by_role("dialog")).to_be_visible()
        rec.hold(a, 4.5)
        a.keyboard.press("Escape")
        a.wait_for_timeout(300)
        rec.say("A wrong answer can be reported; an administrator triages it into a sanitised regression case.")
        rec.click(a, a.get_by_role("button", name="Report a problem"), after=0.6, settle=0.5)
        rec.click(a, a.get_by_label("A citation does not support its statement"), after=0.3, settle=0.2)
        rec.type(
            a, a.get_by_label("Details (optional)"), "Demo report: the second claim cites the wrong month.", chunk=4, per=0.04
        )
        rec.click(a, a.get_by_role("button", name="Send report"), after=0.4, settle=0.6)
        expect(a.get_by_text("Report sent. An administrator will review it.")).to_be_visible()
        rec.hold(a, 2.5)
        rec.click(a, answer.get_by_role("button", name="Close"), after=0.4, settle=0.3)
        fb = json.loads(run([RFA, "admin", "feedback"]))
        mine = max(
            (f for f in fb if f["comment"].startswith("Demo report") and f["triage_status"] == "new"),
            key=lambda f: f["created_at"],
        )
        fid = mine.get("feedback_id") or mine.get("id")
        tri = run(
            [
                RFA,
                "admin",
                "triage",
                "--feedback-id",
                str(fid),
                "--status",
                "regression_case",
                "--note",
                "Citation check case for the next evaluation set",
            ]
        )
        listing = json.dumps(
            {k: mine[k] for k in ("feedback_id", "unit_id", "category", "comment", "triage_status")},
            indent=2,
            ensure_ascii=False,
        )
        rec.card(
            card_page,
            "triage",
            terminal(
                [
                    cmd("rfa admin feedback"),
                    html.escape(listing),
                    "",
                    cmd(f"rfa admin triage --feedback-id {str(fid)[:8]}… --status regression_case"),
                    html.escape(tri.strip()[:900]),
                ]
            ),
            7.0,
            full=False,
            height=800,
        )

        # 9 ---------------------------------------------------------------- brief from the answer
        rec.start(
            "Briefs and four-eyes approval (FR-07)",
            "A brief starts from the answer with its evidence frozen. Its author cannot approve it.",
        )
        a.mouse.wheel(0, -3000)
        a.wait_for_timeout(300)
        rec.click(a, a.get_by_role("button", name="Start a brief from this answer"), after=0.4, settle=0.5)
        rec.type(a, a.get_by_label("Brief title"), "Unit 01 readiness outlook, November", chunk=3, per=0.045, clear=True)
        rec.click(a, a.get_by_role("button", name="Create draft"), after=0.3, settle=0.4)
        a.wait_for_url("**/briefs/**")
        brief_path = a.url.replace(BASE, "")
        expect(a.get_by_test_id("approval-blocked")).to_be_visible()
        a.wait_for_timeout(400)
        rec.hold(a, 2.5)
        rec.point(a, a.get_by_test_id("approval-blocked"), after=3.5)
        rec.click(a, a.get_by_role("tab", name="Preview"), after=3.5, settle=0.5)

        # 10 --------------------------------------------------------------- refusal
        rec.start(
            "Insufficient evidence (FR-06)",
            "A question the evidence cannot answer gets an explicit refusal instead of a guess.",
        )
        rec.click(a, a.locator("nav.rail").get_by_role("link", name="Ask the assistant"), after=0.5, settle=0.8)
        a.locator("#ask-question").wait_for()
        rec.type(a, a.locator("#ask-question"), "Why did readiness drop and who is to blame for it?", chunk=3, per=0.045)
        rec.click(a, a.locator("form button[type=submit]"), after=0.3, settle=0.2)
        refusal = a.get_by_role("heading", name="Not enough evidence to answer")
        rec.wait_until(a, lambda: refusal.is_visible())
        a.wait_for_timeout(300)
        rec.hold(a, 5.0)

        # 11 --------------------------------------------------------------- second analyst, then the leader
        b = context().new_page()
        sign_in(b, "analyst.b", brief_path)
        b.get_by_role("button", name="Approve revision 1").wait_for()
        rec.start(
            "Briefs and four-eyes approval (FR-07)",
            "A second analyst, analyst.b, reviews and approves. The rule is enforced in the service and by a database trigger.",
        )
        rec.park(b, 1000, 500)
        rec.hold(b, 3.0)
        rec.click(b, b.get_by_role("button", name="Approve revision 1"), after=0.4, settle=0.7)
        expect(b.locator(".note.ok")).to_have_text("Approved by analyst.b")
        rec.hold(b, 3.5)
        leader = context().new_page()
        sign_in(leader, "leader", "/briefs")
        rec.say("The leader sees only approved revisions, read-only.")
        rec.park(leader, 900, 600)
        rec.hold(leader, 2.5)
        rec.click(
            leader, leader.get_by_role("link", name="Unit 01 readiness outlook, November", exact=True), after=0.4, settle=0.8
        )
        expect(leader.get_by_text("This is the last approved revision.")).to_be_visible()
        rec.hold(leader, 4.5)

        # 12 --------------------------------------------------------------- delete my data
        rec.start(
            "Privacy (FR-11)",
            "Analysts can delete their questions and answers. The deletion is immediate "
            "and is re-applied after any backup restore.",
        )
        rec.click(a, a.get_by_role("button", name="Delete my questions and answers"), after=1.5, settle=0.5)
        dialog = a.get_by_role("alertdialog")
        expect(dialog).to_be_visible()
        rec.click(a, dialog.get_by_role("button", name="Delete them"), after=0.4, settle=0.8)
        expect(a.locator(".note.ok")).to_contain_text("Deleted")
        rec.hold(a, 3.5)

        # 13 --------------------------------------------------------------- admin data quality
        adm = context().new_page()
        sign_in(adm, "admin")
        adm.get_by_role("heading", name="Data quality", level=1).wait_for()
        rec.start(
            "Data quality (FR-02)",
            "The administrator's report: four sources, rejected rows quarantined with reason codes, and a distribution check.",
        )
        rec.park(adm, 1000, 500)
        rec.hold(adm, 4.0)
        rec.scroll(adm, 500)
        rec.hold(adm, 3.5)
        rec.scroll(adm, 600)
        rec.hold(adm, 3.5)

        # 14 --------------------------------------------------------------- evidence
        rec.start(
            "Testing and evaluation",
            "Every figure is a committed script output. Generation figures use "
            "the mock model, so they test the pipeline, not a language model.",
        )
        rows = [
            ("Backend tests", "202 passed; 86% line and branch coverage", "eval/results/coverage-backend.json"),
            ("Forecast service and web app", "23 and 59 tests passed", "docs/testing.md"),
            ("Browser end to end", "18 passed; 0 WCAG 2.1 AA violations on 5 pages", "eval/results/e2e/"),
            ("Load test (NFR-01)", "11,476 requests, 0 technical failures, every p95 target met", "eval/results/load_test.md"),
            (
                "Forecast final test",
                "MAE 3.98 against 4.59 for seasonal naive; 84.3% coverage; 5 of 5 gates",
                "eval/results/forecast_eval.md",
            ),
            (
                "Assistant (mock model)",
                "Recall@5 95.8% EN, 75.0% AR; 25 of 25 access cases refused",
                "eval/results/assistant_eval.md",
            ),
            ("Clean clone to smoke test", "2 min 59 s (target under 30 min)", "eval/results/clean-clone.txt"),
        ]
        body = (
            "<div class='panel'><div class='kicker'>Recorded results, committed in the repository</div><table>"
            + "".join(
                f"<tr><th>{html.escape(a)}</th><td>{html.escape(b)}</td><td class='src'>{html.escape(c)}</td></tr>"
                for a, b, c in rows
            )
            + "</table></div>"
        )
        rec.card(card_page, "evidence", body, 12.0, full=False, height=800)

        # 15 --------------------------------------------------------------- close
        rec.start("", "")
        rec.card(
            card_page,
            "close",
            (
                "<div class='kicker'>What the demonstration showed, and what it did not</div>"
                "<h1 style='font-size:46px'>Working end to end, with the language model simulated</h1>"
                "<div class='rule'></div><div class='cols'>"
                "<div><h2>Shown on the running stack</h2><ul><li>Forecasts with calibrated intervals and threshold flags</li>"
                "<li>English and Arabic, right to left</li><li>Checked, cited answers and honest refusals</li>"
                "<li>Four-eyes briefs, feedback, deletion, data quality</li></ul></div>"
                "<div><h2>Still to do</h2><ul><li>Evaluate Qwen2.5-7B and bge-m3 on the GPU host, with human ratings</li>"
                "<li>Run CI on GitHub; deploy to the lab host with backups and firewall rules</li>"
                "<li>A beta with analysts (availability and task success)</li></ul></div></div>"
                "<div class='sub' style='font-size:21px;margin-top:40px'>Report, README and evidence: docs/ and eval/results/ in the repository</div>"
            ),
            8.0,
            full=True,
            height=900,
        )

        run([RFA, "admin", "set-threshold", "--unit", "U35", "--value", "65"])
        browser.close()

    HERE.mkdir(parents=True, exist_ok=True)
    (HERE / "frames.json").write_text(json.dumps(rec.frames, indent=1))
    total = sum(f["hold"] for f in rec.frames)
    print(f"{len(rec.frames)} frames, {total:.1f} s")


if __name__ == "__main__":
    main()
