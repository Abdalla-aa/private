"""Browser end-to-end tests against a running stack (Docker Compose behind the edge, or the native dev stack).

    make e2e PORT=8443        # or: cd backend && uv run pytest ../e2e --base-url https://localhost:8443

Needs the demo accounts (make demo-users) and the edge certificate (secrets/certs/tls.crt). Each test signs in
through the real sign-in form; setup that has no screen by design (administration, ADR scope A.5) goes through
the admin API, the same API the `rfa admin` CLI uses. Screenshots land in e2e/output/ (git-ignored); the ones
kept as evidence are copied to eval/results/e2e/.
"""

from __future__ import annotations

import base64
import hashlib
import io
import re
import secrets
import shutil
import ssl
import tarfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest
from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "e2e" / "output"
EVIDENCE = ROOT / "eval" / "results" / "e2e"
AXE_INSTALLED = ROOT / "frontend" / "node_modules" / "axe-core" / "axe.min.js"
WEB_LOCKFILE = ROOT / "frontend" / "pnpm-lock.yaml"
CACHE = ROOT / ".dev" / "cache"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--base-url", default="https://localhost:8443")
    parser.addoption("--accounts", default=str(ROOT / "secrets" / "demo-accounts.txt"))
    parser.addoption("--ca", default=str(ROOT / "secrets" / "certs" / "tls.crt"))
    parser.addoption(
        "--evidence-dir", default=str(EVIDENCE), help="where the screenshots and the axe report kept as evidence go"
    )


@pytest.fixture(scope="session")
def base_url(request: pytest.FixtureRequest) -> str:
    return str(request.config.getoption("--base-url")).rstrip("/")


class Password(str):
    """A password that behaves as a string everywhere except in its repr, which is what reports print."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "'<hidden>'"


class DemoAccounts(Mapping[str, str]):
    """Username -> password, read-only.

    Deliberately not a dict, and its repr hides the passwords: pytest prints fixture values and expands compared
    dicts in failure reports (terminal, JUnit XML, CI artifacts), and a password must never reach a log.
    """

    def __init__(self, passwords: dict[str, str]) -> None:
        self._passwords = passwords

    def __getitem__(self, username: str) -> str:
        return self._passwords[username]

    def __iter__(self) -> Iterator[str]:
        return iter(self._passwords)

    def __len__(self) -> int:
        return len(self._passwords)

    def __repr__(self) -> str:
        return f"<demo accounts {', '.join(sorted(self._passwords))}; passwords hidden>"


@pytest.fixture(scope="session")
def accounts(request: pytest.FixtureRequest) -> DemoAccounts:
    path = Path(request.config.getoption("--accounts"))
    if not path.exists():
        pytest.skip(f"no demo accounts at {path} (run make demo-users)")
    found: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[2].startswith("Demo-"):
            found[parts[0]] = Password(parts[2])
    return DemoAccounts(found)


@pytest.fixture(scope="session")
def verify(request: pytest.FixtureRequest) -> ssl.SSLContext | bool:
    ca = Path(request.config.getoption("--ca"))
    return ssl.create_default_context(cafile=str(ca)) if ca.exists() else False


@pytest.fixture(scope="session")
def axe_script() -> Path:
    """axe-core's browser script at the version the web app's lockfile pins.

    Taken from frontend/node_modules when the web app's dependencies are installed; otherwise downloaded once from
    the npm registry into .dev/cache and checked against the lockfile's integrity hash, so the browser tests need
    no Node.js (CI's stack job and scripts/verify_on_mac.sh run them without it).
    """
    if AXE_INSTALLED.exists():
        return AXE_INSTALLED
    found = re.search(
        r"^  axe-core@(\S+):\n    resolution: \{integrity: (sha512-[A-Za-z0-9+/=]+)\}",
        WEB_LOCKFILE.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if found is None:
        pytest.fail("axe-core is missing from frontend/pnpm-lock.yaml")
    version, integrity = found.groups()
    target = CACHE / f"axe-core-{version}.min.js"
    if not target.exists():
        res = httpx.get(f"https://registry.npmjs.org/axe-core/-/axe-core-{version}.tgz", timeout=60, follow_redirects=True)
        res.raise_for_status()
        if "sha512-" + base64.b64encode(hashlib.sha512(res.content).digest()).decode() != integrity:
            pytest.fail(f"axe-core {version} from the npm registry does not match the lockfile's integrity hash")
        with tarfile.open(fileobj=io.BytesIO(res.content), mode="r:gz") as tar:
            member = tar.extractfile("package/axe.min.js")  # read in memory: nothing is extracted to disk
            if member is None:
                pytest.fail("axe.min.js is missing from the axe-core package")
            CACHE.mkdir(parents=True, exist_ok=True)
            target.write_bytes(member.read())
    return target


class Api:
    """A signed-in API session (cookie + CSRF), for setup and for checks the browser cannot make."""

    def __init__(self, base_url: str, verify: ssl.SSLContext | bool) -> None:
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
def api(base_url: str, verify: ssl.SSLContext | bool, accounts: Mapping[str, str]):  # type: ignore[no-untyped-def]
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


@pytest.fixture(scope="session")
def evidence_dir(request: pytest.FixtureRequest) -> Path:
    """Where evidence goes: eval/results/e2e by default; the verification script points it at its own results."""
    path = Path(request.config.getoption("--evidence-dir"))
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture
def shot(evidence_dir: Path):  # type: ignore[no-untyped-def]
    OUTPUT.mkdir(parents=True, exist_ok=True)

    def take(page: Page, name: str, *, evidence: bool = False, full_page: bool = True) -> Path:
        path = OUTPUT / f"{name}.png"
        page.screenshot(path=path, full_page=full_page)
        if evidence:
            shutil.copy(path, evidence_dir / path.name)
        return path

    return take


@pytest.fixture
def unique() -> str:
    return secrets.token_hex(3)
