"""Generate the API reference from the code: docs/api/openapi.json and docs/api.md.

    backend/.venv/bin/python scripts/api_docs.py          # write both files
    backend/.venv/bin/python scripts/api_docs.py --check  # exit 1 if they differ from the code

The OpenAPI document comes from the FastAPI app itself, so it cannot drift from the routes, their models and their
docstrings. The error table pairs every code in ``rfa.errors.ErrorCode`` with the HTTP statuses that raise it (found
by scanning the source) and a meaning written below; a code without a meaning fails the check.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, get_args

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from rfa.api.app import create_app  # noqa: E402
from rfa.config import Settings  # noqa: E402
from rfa.errors import ErrorCode  # noqa: E402

SPEC_PATH = ROOT / "docs" / "api" / "openapi.json"
MD_PATH = ROOT / "docs" / "api.md"

MEANINGS: dict[str, str] = {
    "invalid_credentials": "Wrong username or password; both cases get the same answer",
    "login_throttled": "Too many failed sign-ins for this username and address; wait `retry_after_s`",
    "unauthenticated": "No valid session; sign in",
    "csrf_failed": "A state-changing request without the session's `X-CSRF-Token`",
    "role_forbidden": "The caller's role may not do this",
    "password_change_required": "An administrator-set password must be changed first",
    "weak_password": "The new password fails the policy",
    "unit_not_found": "The unit does not exist or is not assigned to the caller (indistinguishable)",
    "job_not_found": "The job does not exist or belongs to someone else",
    "brief_not_found": "The brief does not exist or is outside the caller's units",
    "evidence_not_found": "The evidence does not exist or is outside the caller's units",
    "insufficient_history": "Fewer than 24 months of history; no forecast is made",
    "input_too_long": "The question is longer than 1,000 characters",
    "validation_error": "Missing or invalid fields; the detail lists them",
    "idempotency_key_reused": "The Idempotency-Key was used before with a different body",
    "assistant_unavailable": "The model's circuit breaker is open; forecasts and dashboards still work",
    "assistant_disabled": "An administrator switched the assistant off",
    "user_job_limit": "The caller already has a question queued or running",
    "assistant_busy": "No job could finish within the 45 s deadline now; retry after `retry_after_s`",
    "job_running": "The job is running: it cannot be cancelled, and the caller's data cannot be deleted yet",
    "job_finished": "The job already finished, so it cannot be cancelled",
    "revision_conflict": "If-Match is missing or stale: someone saved a newer revision",
    "already_decided": "This revision was already approved or rejected",
    "reason_required": "A rejection needs a reason",
    "self_approval_forbidden": "The caller wrote a revision of this AI-assisted brief, so another analyst must approve it",
    "username_taken": "An account with this username exists",
    "db_unavailable": "The database is unavailable; retry shortly",
    "not_found": "No such route",
    "rate_limited": "The server is protecting its password-hashing capacity; retry shortly",
    "internal_error": "Unexpected error; the response's X-Request-ID identifies it in the logs",
}

# Codes raised without a literal status next to them in the source.
EXTRA_STATUSES: dict[str, set[int]] = {
    "unit_not_found": {404},
    "evidence_not_found": {404},
    "job_not_found": {404},
    "brief_not_found": {404},
    "input_too_long": {422},
    "validation_error": {422},
    "assistant_busy": {503},
    "assistant_unavailable": {503},
    "user_job_limit": {429},
    "not_found": {404},
    "internal_error": {500},
    "role_forbidden": {403},
}

GROUPS = [
    ("Sign-in and session", "/api/v1/auth/"),
    ("Units, readiness and forecasts", "/api/v1/units"),
    ("Assistant", "/api/v1/assistant/"),
    ("Briefs and evidence", ("/api/v1/briefs", "/api/v1/evidence")),
    ("Feedback and the caller's data", ("/api/v1/feedback", "/api/v1/me/")),
    ("Administration", "/api/v1/admin/"),
]


def build_spec() -> dict[str, Any]:
    """The OpenAPI document of the app, built without starting it."""
    return create_app(Settings(env="dev")).openapi()


def raised_statuses() -> dict[str, set[int]]:
    """HTTP statuses per error code, from every ``ProblemError(<status>, "<code>"`` in the backend source."""
    found: dict[str, set[int]] = {code: set(EXTRA_STATUSES.get(code, set())) for code in get_args(ErrorCode)}
    pattern = re.compile(r'ProblemError\(\s*(\d{3}),\s*"([a-z_]+)"')
    for path in (ROOT / "backend" / "rfa").rglob("*.py"):
        for status, code in pattern.findall(path.read_text()):
            found.setdefault(code, set()).add(int(status))
    return found


def _ref_name(schema: dict[str, Any] | None) -> str:
    if not schema:
        return ""
    if "$ref" in schema:
        return "`" + schema["$ref"].rsplit("/", 1)[-1] + "`"
    if schema.get("type") == "array" and "$ref" in schema.get("items", {}):
        return "list of `" + schema["items"]["$ref"].rsplit("/", 1)[-1] + "`"
    return ""


def _first_paragraph(text: str) -> str:
    return " ".join(text.strip().split("\n\n")[0].split())


def render_markdown(spec: dict[str, Any]) -> str:
    """The human-readable reference: conventions, endpoints by area, and every error code."""
    lines = [
        "# API reference",
        "",
        "Generated by `scripts/api_docs.py` from the running code; do not edit by hand. The machine-readable version",
        "is [`api/openapi.json`](api/openapi.json) (OpenAPI 3.1), also served at `/api/docs` when `RFA_ENV` is not `prod`.",
        "",
        "**Conventions.** All paths start with `/api/v1`. Signing in sets the `rfa_session` cookie (HttpOnly,",
        "SameSite=Strict, Secure unless `RFA_COOKIE_SECURE=false` in development) and returns a CSRF token; every POST,",
        "PUT, PATCH and DELETE must send it as `X-CSRF-Token`. Errors are RFC 9457 problem documents",
        "(`application/problem+json`) whose `title` is a stable code from the table at the end; when the client should",
        "retry, the answer carries `Retry-After` and `retry_after_s`. Unit-scoped data is checked in the service and",
        "filtered again by PostgreSQL row-level security, so an unassigned unit and a missing one both answer 404.",
        "",
    ]
    operations = [
        (path, method, op) for path, methods in spec["paths"].items() for method, op in methods.items()
    ]
    for title, prefixes in GROUPS:
        prefixes = (prefixes,) if isinstance(prefixes, str) else prefixes
        rows = [o for o in operations if o[0].startswith(prefixes)]
        if not rows:
            continue
        lines += [f"## {title}", "", "| Method | Path | What it does | Request | Response |", "| --- | --- | --- | --- | --- |"]
        for path, method, op in rows:
            body = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
            ok = next((code for code in op.get("responses", {}) if code.startswith("2")), "")
            out = op.get("responses", {}).get(ok, {}).get("content", {}).get("application/json", {}).get("schema")
            response = (f"{ok} " + _ref_name(out)).strip() if ok else ""
            what = _first_paragraph(op.get("description", "")) or op.get("summary", "")
            lines.append(f"| {method.upper()} | `{path}` | {what} | {_ref_name(body)} | {response} |")
        lines.append("")
    lines += ["## Error codes", "", "| Code | HTTP status | Meaning |", "| --- | --- | --- |"]
    statuses = raised_statuses()
    for code in get_args(ErrorCode):
        shown = ", ".join(str(s) for s in sorted(statuses.get(code, set()))) or "-"
        lines.append(f"| `{code}` | {shown} | {MEANINGS[code]} |")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    """Write the reference, or with --check report whether the committed files match the code."""
    missing = [code for code in get_args(ErrorCode) if code not in MEANINGS]
    if missing:
        print("error codes without a meaning in scripts/api_docs.py:", ", ".join(missing))
        return 1
    spec = build_spec()
    spec_text = json.dumps(spec, indent=2, ensure_ascii=False) + "\n"
    md_text = render_markdown(spec)
    if "--check" in sys.argv:
        stale = [p for p, text in ((SPEC_PATH, spec_text), (MD_PATH, md_text)) if not p.exists() or p.read_text() != text]
        if stale:
            print("API reference is out of date; run: backend/.venv/bin/python scripts/api_docs.py")
            return 1
        print("API reference matches the code")
        return 0
    SPEC_PATH.parent.mkdir(parents=True, exist_ok=True)
    SPEC_PATH.write_text(spec_text)
    MD_PATH.write_text(md_text)
    print(f"wrote {SPEC_PATH.relative_to(ROOT)} ({len(spec['paths'])} paths) and {MD_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
