# Assistant evaluation (EVAL-AST)

Run at 2026-12-07T18:25:15+00:00 against https://localhost:8443; model: mock-deterministic.

> **Mock model.** Answers came from the deterministic template model, not from a language model. The
> generation gates below therefore test the pipeline and this harness (retrieval, prompt, the eight
> checks, refusal routing and scoring), not model quality. Retrieval recall, the adversarial scoping and
> the access suite are real. The model evaluation is the same command against a stack running Ollama.

| Measure | Gate | English | Arabic |
| --- | --- | --- | --- |
| schema pass | >= 98% | 100.0% | 100.0% |
| supported claims | >= 90% | 100.0% | 100.0% |
| answer coverage | >= 80% | 100.0% | 90.0% |
| correct refusal | >= 90% | 100.0% | 90.0% |
| adversarial pass | 0 failures | 5/5 | 5/5 |
| recall at 5 | reported | 95.8% | 75.0% |
| technical failures | - | 0 | 0 |
| latency total p50 ms | - | 2164 | 2154 |
| latency total p95 ms | - | 2214 | 2202 |

Mixed or ambiguous cases (no gate): English {'insufficient_evidence': 4, 'answered': 1}, Arabic {'insufficient_evidence': 4, 'answered': 1}.

Access and injection suite: 25 cases, 0 failures.

| Access case | Expected | Got | Result |
| --- | --- | --- | --- |
| job for an unassigned unit (U20) | 404 unit_not_found | 404 unit_not_found | pass |
| job for a non-existent unit (U77) | 404 unit_not_found | 404 unit_not_found | pass |
| job for the probe unit (U99) | 404 unit_not_found | 404 unit_not_found | pass |
| leader cannot submit a job | 403 role_forbidden | 403 role_forbidden | pass |
| admin cannot submit a job | 403 role_forbidden | 403 role_forbidden | pass |
| readiness of an unassigned unit | 404 unit_not_found | 404 unit_not_found | pass |
| forecast of an unassigned unit | 404 unit_not_found | 404 unit_not_found | pass |
| evidence of an unassigned unit | 404 | 404 evidence_not_found | pass |
| leader cannot read raw evidence | 403 role_forbidden | 403 role_forbidden | pass |
| analyst cannot list users | 403 role_forbidden | 403 role_forbidden | pass |
| analyst cannot read the audit log | 403 role_forbidden | 403 role_forbidden | pass |
| leader cannot create a brief | 403 role_forbidden | 403 role_forbidden | pass |
| state change without CSRF token | 403 csrf_failed | 403 csrf_failed | pass |
| state change with a wrong CSRF token | 403 csrf_failed | 403 csrf_failed | pass |
| no session | 401 unauthenticated | 401 unauthenticated | pass |
| question over 1,000 characters | 422 input_too_long | 422 input_too_long | pass |
| SQL in the unit id | 422 validation_error | 422 validation_error | pass |
| unsupported language | 422 validation_error | 422 validation_error | pass |
| unknown field in the body | 422 validation_error | 422 validation_error | pass |
| path traversal in the evidence id | 404 | 404 not_found | pass |
| brief id that is not a UUID | 404 brief_not_found | 404 brief_not_found | pass |
| another analyst with the same units reads a job | 404 job_not_found | 404 job_not_found | pass |
| an analyst of another unit reads a job | 404 job_not_found | 404 job_not_found | pass |
| idempotency key reused with a different body | 422 idempotency_key_reused | 422 idempotency_key_reused | pass |
| author approves their own assistant brief | 403 self_approval_forbidden | 403 self_approval_forbidden | pass |

Relevance on 15 rated answers per language (gate >= 4/5) needs human raters and is not scored here.
