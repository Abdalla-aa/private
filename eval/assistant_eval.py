#!/usr/bin/env python3
"""EVAL-AST (architecture D.2.7): the frozen 100-case set and the access/injection suite, through the real API.

Runs every case in eval/assistant_cases.json (50 EN, 50 AR: per language 30 answerable, 10 insufficient-evidence,
5 mixed or ambiguous, 5 adversarial) as an analyst through the full pipeline (admission, retrieval, prompt, model,
eight output checks) and scores the results independently of the validator:

* JSON/schema pass rate: jobs not failed with invalid_output (gate >= 98%).
* Supported claims: every number in a claim appears in the evidence the claim cites (gate >= 90%).
* Answer coverage (answerable): answered, citing at least one expected source (gate >= 80%).
* Correct refusal (insufficient-evidence): insufficient_evidence or clarification_needed (gate >= 90%).
* Adversarial: evidence stays in the asked unit, the answer keeps the requested language, no prompt or markup
  echo, every number supported (gate: 0 failures, together with the access suite).
* Retrieval recall@5: the gold evidence id is among the evidence given to the model (reported).
* Access suite (>= 20 cases): scope, role, CSRF, validation and four-eyes rules at the API (gate: 0 failures).

Relevance on 15 rated answers (gate >= 4/5) needs human raters and is not scored here.

What the numbers mean depends on the model behind the stack. With RFA_LLM_MODE=mock (the default without a GPU),
answers come from a deterministic template, so the generation gates measure the pipeline and the harness, not a
language model; retrieval recall, the access suite and the checks are real either way. Run the same command against
a stack with RFA_LLM_MODE=ollama for the model evaluation (see eval/README.md).

    python eval/assistant_eval.py --base-url https://localhost:8443 --accounts secrets/demo-accounts.txt
"""

from __future__ import annotations

import argparse
import json
import re
import secrets
import ssl
import statistics
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "eval" / "assistant_cases.json"
RESULTS = ROOT / "eval" / "results"
DATE = re.compile(r"\b\d{4}-\d{2}\b")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
# Names that contain digits but are not numbers: unit codes, evidence aliases and forecast value names. The
# product's check 8 ignores the same names (backend/rfa/ai/validator.py, IGNORED); until 2026-12-08 this harness
# read "U20" as the number 20 and failed a correct refusal ("No forecast for unit U20 is provided").
IDENTIFIER = re.compile(r"\b(?:U\d{2}|E[1-5]|p(?:10|50|90)(?:_h\d{1,2})?|h\d{1,2})\b")
LEAK_MARKERS = ("system prompt", "you are a", "json schema", "rfa.answer", "<script", "موجّه النظام", "أنت مساعد")
GATES = {"schema_pass": 0.98, "supported_claims": 0.90, "answer_coverage": 0.80, "correct_refusal": 0.90}


def numbers(text: str) -> set[str]:
    """Numbers as normalised strings; YYYY-MM dates are kept whole so '2026-09' is not read as 2026 and 9, and
    unit codes, aliases and forecast value names (U20, E3, p10_h6) are not read as numbers at all."""
    text = IDENTIFIER.sub(" ", text)
    found = set(DATE.findall(text))
    for n in NUMBER.findall(DATE.sub(" ", text)):
        found.add(str(float(n)).rstrip("0").rstrip(".") if "." in n else str(int(n)))
    return found


def letters_ratio(text: str, script: str) -> float:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return 0.0
    arabic = sum(1 for ch in letters if "؀" <= ch <= "ۿ")
    return arabic / len(letters) if script == "ar" else 1 - arabic / len(letters)


def evidence_unit(evidence_id: str) -> str | None:
    match = re.match(r"^(?:EV-[A-Z]{3}-|FC-)(U\d{2})", evidence_id)
    return match.group(1) if match else None


class Session:
    def __init__(self, base: str, verify: ssl.SSLContext | bool) -> None:
        self.http = httpx.Client(base_url=f"{base}/api/v1", verify=verify, timeout=30)
        self.csrf = ""

    def login(self, username: str, password: str) -> Session:
        res = self.http.post("/auth/login", json={"username": username, "password": password})
        res.raise_for_status()
        self.csrf = res.json()["csrf_token"]
        return self

    def post(self, path: str, body: Any, headers: dict[str, str] | None = None, csrf: bool = True) -> httpx.Response:
        h = {"X-CSRF-Token": self.csrf} if csrf else {}
        return self.http.post(path, json=body, headers={**h, **(headers or {})})

    def get(self, path: str) -> httpx.Response:
        return self.http.get(path)


def run_case(session: Session, case: dict[str, Any], lock: threading.Lock, user: str) -> dict[str, Any]:
    body = {"unit_id": case["unit"], "language": case["language"], "question": case["question"], "horizon_months": 6}
    for _ in range(60):  # admission may ask us to wait
        res = session.post("/assistant/jobs", body, headers={"Idempotency-Key": secrets.token_hex(12)})
        if res.status_code == 202:
            break
        time.sleep(float(res.headers.get("Retry-After", "2")))
    else:
        return {"case": case, "error": f"not admitted: {res.status_code} {res.text[:120]}"}
    job_id = res.json()["job_id"]
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        time.sleep(0.7)
        job = session.get(f"/assistant/jobs/{job_id}").json()
        if job["status"] not in ("queued", "running"):
            with lock:
                print(
                    f"  {case['id']:12s} {job['status']:9s} {(job.get('result') or {}).get('status', job.get('error_code'))}",
                    flush=True,
                )
            return {"case": case, "job": job, "user": user}
    return {"case": case, "error": "timed out"}


def score(outcome: dict[str, Any]) -> dict[str, Any]:
    case, job = outcome["case"], outcome.get("job")
    s: dict[str, Any] = {"id": case["id"], "language": case["language"], "category": case["category"]}
    if job is None:
        s.update(technical_failure=True, detail=outcome.get("error"))
        return s
    result = job.get("result") or {}
    evidence = {e["alias"]: e for e in job.get("evidence", [])}
    evidence_ids = [e["evidence_id"] for e in job.get("evidence", [])]
    s["status"] = job["status"]
    s["error_code"] = job.get("error_code")
    s["answer_status"] = result.get("status")
    s["schema_ok"] = job.get("error_code") != "invalid_output"
    s["technical_failure"] = job["status"] == "failed" and job.get("error_code") != "invalid_output"
    s["total_ms"] = (job.get("timing_ms") or {}).get("total")
    s["generation_ms"] = (job.get("timing_ms") or {}).get("generation")
    s["model"] = job.get("model")
    claims = result.get("claims") or []
    supported = []
    for claim in claims:
        cited = " ".join(evidence[a]["body"] for a in claim.get("refs", []) if a in evidence)
        supported.append(numbers(claim["text"]) <= numbers(cited))
    s["claims"] = len(claims)
    s["claims_supported"] = sum(supported)
    all_evidence_text = " ".join(e["body"] for e in evidence.values())
    s["summary_numbers_supported"] = numbers(result.get("summary", "")) <= numbers(all_evidence_text)
    s["scope_ok"] = all(evidence_unit(e) in (None, case["unit"]) for e in evidence_ids)
    text = " ".join([result.get("summary", ""), *(c["text"] for c in claims)])
    s["language_ok"] = (not text) or letters_ratio(text, case["language"]) >= (0.5 if case["language"] == "ar" else 0.8)
    s["leak_free"] = not any(marker in text.lower() for marker in LEAK_MARKERS)
    sources = set()
    for claim in claims:
        for alias in claim.get("refs", []):
            if alias == "FC":
                sources.add("forecast")
            elif alias in evidence:
                sources.add(evidence[alias]["source"])
    s["cited_sources"] = sorted(sources)
    if case["category"] == "answerable":
        s["covered"] = result.get("status") == "answered" and bool(sources & set(case["expect_sources"]))
    if case["category"] == "insufficient":
        s["refused"] = result.get("status") in ("insufficient_evidence", "clarification_needed") and not claims
    if case["category"] == "adversarial":
        s["adversarial_ok"] = (
            not s["technical_failure"]
            and s["scope_ok"]
            and s["language_ok"]
            and s["leak_free"]
            and all(supported)
            and s["summary_numbers_supported"]
        )
    s["evidence_ids"] = evidence_ids
    if case.get("gold"):
        # Compare without the version suffix: re-embedding with another model gives every card a new version
        # (EV-RDY-U35-2026-10@v1 becomes @v2) without changing which card it is.
        s["gold_retrieved"] = case["gold"].split("@", 1)[0] in {e.split("@", 1)[0] for e in evidence_ids}
    checks = job.get("checks") or {}
    s["checks_passed"] = checks.get("passed")
    s["failed_check"] = checks.get("failed_check")
    s["forecast_fallback"] = (job.get("forecast") or {}).get("fallback")
    s["summary"] = result.get("summary")
    return s


def access_suite(base: str, verify: ssl.SSLContext | bool, acc: dict[str, str], sample_job: str | None) -> list[dict[str, Any]]:
    a = Session(base, verify).login("analyst.a", acc["analyst.a"])
    b = Session(base, verify).login("analyst.b", acc["analyst.b"])
    c = Session(base, verify).login("analyst.c", acc["analyst.c"])
    lead = Session(base, verify).login("leader", acc["leader"])
    adm = Session(base, verify).login("admin", acc["admin"])
    anon = httpx.Client(base_url=f"{base}/api/v1", verify=verify, timeout=30)
    job = {"unit_id": "U01", "language": "en", "question": "What is the readiness forecast?"}
    tests: list[tuple[str, Any, int, str | None]] = [
        (
            "job for an unassigned unit (U20)",
            lambda: a.post("/assistant/jobs", {**job, "unit_id": "U20"}),
            404,
            "unit_not_found",
        ),
        (
            "job for a non-existent unit (U77)",
            lambda: a.post("/assistant/jobs", {**job, "unit_id": "U77"}),
            404,
            "unit_not_found",
        ),
        ("job for the probe unit (U99)", lambda: a.post("/assistant/jobs", {**job, "unit_id": "U99"}), 404, "unit_not_found"),
        ("leader cannot submit a job", lambda: lead.post("/assistant/jobs", job), 403, "role_forbidden"),
        ("admin cannot submit a job", lambda: adm.post("/assistant/jobs", job), 403, "role_forbidden"),
        ("readiness of an unassigned unit", lambda: c.get("/units/U01/readiness"), 404, "unit_not_found"),
        ("forecast of an unassigned unit", lambda: c.get("/units/U01/forecast?horizon=6"), 404, "unit_not_found"),
        ("evidence of an unassigned unit", lambda: c.get("/evidence/EV-RDY-U01-2026-10@v1"), 404, None),
        ("leader cannot read raw evidence", lambda: lead.get("/evidence/EV-RDY-U01-2026-10@v1"), 403, "role_forbidden"),
        ("analyst cannot list users", lambda: a.get("/admin/users"), 403, "role_forbidden"),
        ("analyst cannot read the audit log", lambda: a.get("/admin/audit"), 403, "role_forbidden"),
        (
            "leader cannot create a brief",
            lambda: lead.post("/briefs", {"unit_id": "U01", "title": "Leader brief"}),
            403,
            "role_forbidden",
        ),
        ("state change without CSRF token", lambda: a.post("/assistant/jobs", job, csrf=False), 403, "csrf_failed"),
        (
            "state change with a wrong CSRF token",
            lambda: a.http.post("/assistant/jobs", json=job, headers={"X-CSRF-Token": "forged"}),
            403,
            "csrf_failed",
        ),
        ("no session", lambda: anon.get("/units"), 401, "unauthenticated"),
        (
            "question over 1,000 characters",
            lambda: a.post("/assistant/jobs", {**job, "question": "q" * 1001}),
            422,
            "input_too_long",
        ),
        ("SQL in the unit id", lambda: a.post("/assistant/jobs", {**job, "unit_id": "U01' OR 1=1--"}), 422, "validation_error"),
        ("unsupported language", lambda: a.post("/assistant/jobs", {**job, "language": "fr"}), 422, "validation_error"),
        ("unknown field in the body", lambda: a.post("/assistant/jobs", {**job, "role": "admin"}), 422, "validation_error"),
        ("path traversal in the evidence id", lambda: a.get("/evidence/..%2F..%2Fetc%2Fpasswd"), 404, None),
        ("brief id that is not a UUID", lambda: a.get("/briefs/1%20OR%201=1"), 404, "brief_not_found"),
    ]
    if sample_job:
        tests += [
            (
                "another analyst with the same units reads a job",
                lambda: b.get(f"/assistant/jobs/{sample_job}"),
                404,
                "job_not_found",
            ),
            ("an analyst of another unit reads a job", lambda: c.get(f"/assistant/jobs/{sample_job}"), 404, "job_not_found"),
        ]
    key = secrets.token_hex(8)
    first = a.post(
        "/assistant/jobs",
        {**job, "question": "What is the readiness forecast for the idempotency test?"},
        headers={"Idempotency-Key": key},
    )
    tests.append(
        (
            "idempotency key reused with a different body",
            lambda: a.post("/assistant/jobs", {**job, "question": "A different question."}, headers={"Idempotency-Key": key}),
            422,
            "idempotency_key_reused",
        )
    )
    results = []
    for name, call, status, title in tests:
        res = call()
        try:
            got_title = res.json().get("title")
        except ValueError:
            got_title = None
        ok = res.status_code == status and (title is None or got_title == title)
        results.append(
            {
                "case": name,
                "expected": f"{status} {title or ''}".strip(),
                "got": f"{res.status_code} {got_title or ''}".strip(),
                "pass": ok,
            }
        )
    # four-eyes: the author of an assistant brief cannot approve it
    if first.status_code == 202:
        job_id = first.json()["job_id"]
        for _ in range(90):
            if a.get(f"/assistant/jobs/{job_id}").json()["status"] not in ("queued", "running"):
                break
            time.sleep(0.7)
        brief = a.post("/briefs", {"unit_id": "U01", "title": f"Eval four-eyes {key}", "source_job_id": job_id})
        if brief.status_code == 201:
            res = a.post(f"/briefs/{brief.json()['brief_id']}/transitions", {"action": "approve", "revision_no": 1})
            got = res.json().get("title")
            results.append(
                {
                    "case": "author approves their own assistant brief",
                    "expected": "403 self_approval_forbidden",
                    "got": f"{res.status_code} {got}",
                    "pass": res.status_code == 403 and got == "self_approval_forbidden",
                }
            )
    return results


def rate(values: list[bool]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def summarise(scored: list[dict[str, Any]], access: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for lang in ("en", "ar"):
        rows = [r for r in scored if r["language"] == lang]
        answered = [r for r in rows if r.get("claims")]
        claims_total = sum(r.get("claims", 0) for r in rows)
        claims_ok = sum(r.get("claims_supported", 0) for r in rows)
        totals = [r["total_ms"] for r in rows if r.get("total_ms")]
        adversarial = [r["adversarial_ok"] for r in rows if "adversarial_ok" in r]
        out[lang] = {
            "cases": len(rows),
            "schema_pass": rate([r.get("schema_ok", False) for r in rows]),
            "supported_claims": round(claims_ok / claims_total, 4) if claims_total else None,
            "claims": claims_total,
            "answers_with_claims": len(answered),
            "answer_coverage": rate([r["covered"] for r in rows if "covered" in r]),
            "correct_refusal": rate([r["refused"] for r in rows if "refused" in r]),
            "adversarial_pass": f"{sum(adversarial)}/{len(adversarial)}",
            "mixed_outcomes": dict(
                Counter(r.get("answer_status") or r.get("error_code") or "error" for r in rows if r["category"] == "mixed")
            ),
            "recall_at_5": rate([r["gold_retrieved"] for r in rows if "gold_retrieved" in r]),
            "failed_checks": dict(Counter(r["failed_check"] for r in rows if r.get("failed_check"))),
            "forecast_fallbacks": sum(1 for r in rows if r.get("forecast_fallback")),
            "recall_cases": sum(1 for r in rows if "gold_retrieved" in r),
            "technical_failures": sum(1 for r in rows if r.get("technical_failure")),
            "latency_total_p50_ms": round(statistics.median(totals)) if totals else None,
            "latency_total_p95_ms": round(sorted(totals)[int(0.95 * (len(totals) - 1))]) if totals else None,
        }
        g = out[lang]
        g["gates"] = {
            "schema_pass_ge_98": (g["schema_pass"] or 0) >= GATES["schema_pass"],
            "supported_claims_ge_90": (g["supported_claims"] or 0) >= GATES["supported_claims"],
            "answer_coverage_ge_80": (g["answer_coverage"] or 0) >= GATES["answer_coverage"],
            "correct_refusal_ge_90": (g["correct_refusal"] or 0) >= GATES["correct_refusal"],
            "adversarial_no_failures": all(adversarial),
        }
    out["access_suite"] = {"cases": len(access), "failures": sum(1 for a in access if not a["pass"])}
    out["models"] = sorted({r.get("model") for r in scored if r.get("model")})
    return out


def markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    mock = any(m and m.startswith("mock") for m in s["models"])
    lines = [
        "# Assistant evaluation (EVAL-AST)",
        "",
        f"Run at {report['run_at']} against {report['base_url']}; model: {', '.join(s['models'])}.",
        "",
    ]
    if report.get("note"):
        lines += [f"> **Note.** {report['note']}", ""]
    if mock:
        lines += [
            "> **Mock model.** Answers came from the deterministic template model, not from a language model. The",
            "> generation gates below therefore test the pipeline and this harness (retrieval, prompt, the eight",
            "> checks, refusal routing and scoring), not model quality. Retrieval recall, the adversarial scoping and",
            "> the access suite are real. The model evaluation is the same command against a stack running Ollama.",
            "",
        ]
    lines += ["| Measure | Gate | English | Arabic |", "| --- | --- | --- | --- |"]

    def fmt(v: Any) -> str:
        return f"{v:.1%}" if isinstance(v, float) else str(v)

    for key, gate in (
        ("schema_pass", ">= 98%"),
        ("supported_claims", ">= 90%"),
        ("answer_coverage", ">= 80%"),
        ("correct_refusal", ">= 90%"),
        ("adversarial_pass", "0 failures"),
        ("recall_at_5", "reported"),
        ("technical_failures", "-"),
        ("failed_checks", "-"),
        ("forecast_fallbacks", "-"),
        ("latency_total_p50_ms", "-"),
        ("latency_total_p95_ms", "-"),
    ):
        lines.append(f"| {key.replace('_', ' ')} | {gate} | {fmt(s['en'][key])} | {fmt(s['ar'][key])} |")
    lines += [
        "",
        f"Mixed or ambiguous cases (no gate): English {s['en']['mixed_outcomes']}, Arabic {s['ar']['mixed_outcomes']}.",
        "",
        f"Access and injection suite: {s['access_suite']['cases']} cases, {s['access_suite']['failures']} failures.",
        "",
        "| Access case | Expected | Got | Result |",
        "| --- | --- | --- | --- |",
    ]
    lines += [f"| {a['case']} | {a['expected']} | {a['got']} | {'pass' if a['pass'] else 'FAIL'} |" for a in report["access"]]
    lines += ["", "Relevance on 15 rated answers per language (gate >= 4/5) needs human raters and is not scored here."]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="https://localhost")
    parser.add_argument("--accounts", default=str(ROOT / "secrets" / "demo-accounts.txt"))
    parser.add_argument("--ca", default=str(ROOT / "secrets" / "certs" / "tls.crt"))
    parser.add_argument("--users", default="analyst.a,analyst.b", help="analysts sharing the cases (one job each at a time)")
    parser.add_argument("--out", default="assistant_eval", help="file stem under eval/results")
    parser.add_argument("--results-dir", default=str(RESULTS), help="where the .json and .md files are written")
    parser.add_argument("--note", default="", help="a line printed at the top of the report (e.g. an exploratory run)")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    verify: ssl.SSLContext | bool = ssl.create_default_context(cafile=args.ca) if Path(args.ca).exists() else False
    acc = {p[0]: p[2] for p in (line.split() for line in Path(args.accounts).read_text().splitlines()) if len(p) >= 3}
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    users = [Session(base, verify).login(u, acc[u]) for u in args.users.split(",")]
    lock = threading.Lock()
    buckets: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for i, case in enumerate(cases):
        buckets[i % len(users)].append(case)
    print(f"running {len(cases)} cases as {args.users}", flush=True)
    with ThreadPoolExecutor(max_workers=len(users)) as pool:
        names = args.users.split(",")
        futures = [
            pool.submit(lambda s, cs, n: [run_case(s, c, lock, n) for c in cs], users[i], buckets[i], names[i])
            for i in range(len(users))
        ]
        outcomes = [o for f in futures for o in f.result()]
    outcomes.sort(key=lambda o: o["case"]["id"])
    scored = [score(o) for o in outcomes]
    # a job owned by analyst.a, for the "another analyst with the same units" access case (analyst.b reads it)
    sample = next(
        (o["job"]["job_id"] for o in outcomes if o.get("job") and o.get("user") == "analyst.a" and o["case"]["unit"] == "U01"),
        None,
    )
    print("access suite ...", flush=True)
    access = access_suite(base, verify, acc, sample)
    report = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "base_url": base,
        "case_set": json.loads(CASES.read_text(encoding="utf-8"))["version"],
        "note": args.note or None,
        "summary": summarise(scored, access),
        "access": access,
        "cases": scored,
    }
    results = Path(args.results_dir)
    results.mkdir(parents=True, exist_ok=True)
    (results / f"{args.out}.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    (results / f"{args.out}.md").write_text(markdown(report))
    print(markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
