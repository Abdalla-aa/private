"""Browser end-to-end tests against a running stack (Docker Compose behind the edge, or the native dev stack).

    make e2e PORT=8443        # or: cd backend && uv run pytest ../e2e --base-url https://localhost:8443

Needs the demo accounts (make demo-users) and the edge certificate (secrets/certs/tls.crt). Each test signs in
through the real sign-in form; setup that has no screen by design (administration, ADR scope A.5) goes through
the admin API, the same API the `rfa admin` CLI uses. Screenshots land in e2e/output/ (git-ignored); the ones
kept as evidence are copied to eval/results/e2e/.
"""

from __future__ import annotations

import secrets
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "e2e" / "output"
EVIDENCE = ROOT / "eval" / "results" / "e2e"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--base-url", default="https://localhost:8443")
    parser.addoption("--accounts", default=str(ROOT / "secrets" / "demo-accounts.txt"))
    parser.addoption("--ca", default=str(ROOT / "secrets" / "certs" / "tls.crt"))


@pytest.fixture(scope="session")
def base_url(request: pytest.FixtureRequest) -> str:
    return str(request.config.getoption("--base-url")).rstrip("/")


@pytest.fixture(scope="session")
def accounts(request: pytest.FixtureRequest) -> dict[str, str]:
    path = Path(request.config.getoption("--accounts"))
    if not path.exists():
        pytest.skip(f"no demo accounts at {path} (run make demo-users)")
    found = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[2].startswith("Demo-"):
            found[parts[0]] = parts[2]
    return found


@pytest.fixture(scope="session")
def verify(request: pytest.FixtureRequest) -> str | bool:
    ca = Path(request.config.getoption("--ca"))
    return str(ca) if ca.exists() else False


class Api:
    """A signed-in API session (cookie + CSRF), for setup and for checks the browser cannot make."""

    def __init__(self, base_url: str, verify: str | bool) -> None:
        self.http = httpx.Client(base_url=f"{base_url}/api/v1", verify=verify, timeout=20)
        self.csrf = ""

    def login(self, username: str, password: str) -> Api:
        res = self.http.post("/auth/login", json={"username": username, "password": password})
        res.raise_for_status()
        self.csrf = res.json()["csrf_token"]
        return self

    def get(self, path: str) -> httpx.Response:
        return self.http.get(path)

    def send(self, method: str, path: str, body: Any = None) -> httpx.Response:
        return self.http.request(method, path, json=body, headers={"X-CSRF-Token": self.csrf})


@pytest.fixture
def api(base_url: str, verify: str | bool, accounts: dict[str, str]):  # type: ignore[no-untyped-def]
    sessions: list[Api] = []

    def make(username: str, password: str | None = None) -> Api:
        session = Api(base_url, verify).login(username, password or accounts[username])
        sessions.append(session)
        return session

    yield make
    for s in sessions:
        s.http.close()


@pytest.fixture(scope="session")
def playwright_instance() -> Iterator[Playwright]:
    with sync_playwright() as p:
        yield p


@pytest.fixture(scope="session")
def browser(playwright_instance: Playwright) -> Iterator[Browser]:
    b = playwright_instance.chromium.launch()
    yield b
    b.close()


@pytest.fixture
def context(browser: Browser) -> Iterator[BrowserContext]:
    ctx = browser.new_context(ignore_https_errors=True, viewport={"width": 1440, "height": 900}, locale="en-GB")
    yield ctx
    ctx.close()


@pytest.fixture
def page(context: BrowserContext) -> Iterator[Page]:
    p = context.new_page()
    p.set_default_timeout(15_000)
    yield p


@pytest.fixture
def new_page(browser: Browser):  # type: ignore[no-untyped-def]
    """A page in a separate browser context, for a second user acting at the same time."""
    contexts: list[BrowserContext] = []

    def make() -> Page:
        ctx = browser.new_context(ignore_https_errors=True, viewport={"width": 1440, "height": 900}, locale="en-GB")
        contexts.append(ctx)
        p = ctx.new_page()
        p.set_default_timeout(15_000)
        return p

    yield make
    for ctx in contexts:
        ctx.close()


@pytest.fixture
def sign_in(base_url: str, accounts: dict[str, str]):  # type: ignore[no-untyped-def]
    def do(page: Page, username: str, password: str | None = None, *, path: str = "/") -> Page:
        page.goto(f"{base_url}{path}")
        page.get_by_label("Username").fill(username)
        page.get_by_label("Password").fill(password or accounts[username])
        page.get_by_role("button", name="Sign in").click()
        page.wait_for_function("() => !location.pathname.startsWith('/signin')")
        return page

    return do


@pytest.fixture
def shot():  # type: ignore[no-untyped-def]
    OUTPUT.mkdir(parents=True, exist_ok=True)

    def take(page: Page, name: str, *, evidence: bool = False, full_page: bool = True) -> Path:
        path = OUTPUT / f"{name}.png"
        page.screenshot(path=path, full_page=full_page)
        if evidence:
            EVIDENCE.mkdir(parents=True, exist_ok=True)
            shutil.copy(path, EVIDENCE / path.name)
        return path

    return take


@pytest.fixture
def unique() -> str:
    return secrets.token_hex(3)
