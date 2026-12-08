# RFA verification run 20261208T113828Z

| Step | Result | Seconds |
| --- | --- | --- |
| secrets | PASS | 1 |
| clean-existing | PASS | 0 |
| python-env | PASS | 1 |
| build | PASS | 9 |
| up | PASS | 23 |
| seed | PASS | 16 |
| demo-users | PASS | 2 |
| smoke-mock | PASS | 3 |
| check-networks | PASS | 0 |
| egress-test | PASS | 1 |
| browser-tests | PASS | 26 |
| heldout-hashing | PASS | 0 |
| pull-models | PASS | 2 |
| container-reaches-ollama | PASS | 0 |
| warm-up | PASS | 1 |
| switch-to-ollama | PASS | 8 |
| reembed-with-bge-m3 | PASS | 317 |
| forecasts-ready | PASS | 15 |
| heldout-bge-m3 | PASS | 0 |
| smoke-real-model | FAIL | 4 |
| assistant-eval-real-model | PASS | 170 |
| assistant-eval-v5-exploratory | PASS | 260 |
| export-answers | PASS | 0 |

## Held-out retrieval test: heldout-retrieval-1 with bge-m3

Run at 2026-12-07T19:51:43+00:00 on commit `353838502441`; policy r2-recency, top 5; snapshot synth-v2; case file SHA-256 `d6c77c4b593228b8...`; 116 cases.

Recall@5 is the share of cases whose gold evidence is among the five items r2 gives the model; brackets are
Wilson 95 % intervals. Baselines use r2's own legs and filters alone.

| Group | n | r2 | recency only | full text only | vectors only | r2 MRR@5 |
| --- | --- | --- | --- | --- | --- | --- |
| en/all | 58 | 94.8% [86%-98%] | 55.2% | 84.5% | 55.2% | 0.735 |
| en/current | 32 | 100.0% [89%-100%] | 100.0% | 93.8% | 21.9% | 0.964 |
| en/document | 10 | 90.0% [60%-98%] | 0.0% | 90.0% | 100.0% | 0.500 |
| en/named_month | 16 | 87.5% [64%-96%] | 0.0% | 62.5% | 93.8% | 0.423 |
| en/primary | 42 | 97.6% [88%-100%] | 76.2% | 92.9% | 40.5% | 0.853 |
| en/current/budget | 8 | 100.0% [68%-100%] | 100.0% | 100.0% | 50.0% | 1.000 |
| en/current/maintenance | 8 | 100.0% [68%-100%] | 100.0% | 100.0% | 12.5% | 1.000 |
| en/current/personnel | 8 | 100.0% [68%-100%] | 100.0% | 75.0% | 12.5% | 0.917 |
| en/current/readiness | 8 | 100.0% [68%-100%] | 100.0% | 100.0% | 12.5% | 0.938 |
| en/document/document | 10 | 90.0% [60%-98%] | 0.0% | 90.0% | 100.0% | 0.500 |
| en/named_month/budget | 4 | 100.0% [51%-100%] | 0.0% | 75.0% | 100.0% | 0.417 |
| en/named_month/maintenance | 4 | 100.0% [51%-100%] | 0.0% | 75.0% | 100.0% | 0.500 |
| en/named_month/personnel | 4 | 75.0% [30%-95%] | 0.0% | 50.0% | 100.0% | 0.425 |
| en/named_month/readiness | 4 | 75.0% [30%-95%] | 0.0% | 50.0% | 75.0% | 0.350 |
| ar/all | 58 | 86.2% [75%-93%] | 55.2% | 65.5% | 41.4% | 0.655 |
| ar/current | 32 | 93.8% [80%-98%] | 100.0% | 62.5% | 6.2% | 0.855 |
| ar/document | 10 | 100.0% [72%-100%] | 0.0% | 100.0% | 100.0% | 0.583 |
| ar/named_month | 16 | 62.5% [39%-82%] | 0.0% | 50.0% | 75.0% | 0.299 |
| ar/primary | 42 | 95.2% [84%-99%] | 76.2% | 71.4% | 28.6% | 0.790 |
| ar/current/budget | 8 | 100.0% [68%-100%] | 100.0% | 100.0% | 12.5% | 1.000 |
| ar/current/maintenance | 8 | 100.0% [68%-100%] | 100.0% | 75.0% | 12.5% | 0.817 |
| ar/current/personnel | 8 | 100.0% [68%-100%] | 100.0% | 50.0% | 0.0% | 0.854 |
| ar/current/readiness | 8 | 75.0% [41%-93%] | 100.0% | 25.0% | 0.0% | 0.750 |
| ar/document/document | 10 | 100.0% [72%-100%] | 0.0% | 100.0% | 100.0% | 0.583 |
| ar/named_month/budget | 4 | 100.0% [51%-100%] | 0.0% | 50.0% | 100.0% | 0.425 |
| ar/named_month/maintenance | 4 | 75.0% [30%-95%] | 0.0% | 75.0% | 100.0% | 0.333 |
| ar/named_month/personnel | 4 | 50.0% [15%-85%] | 0.0% | 50.0% | 75.0% | 0.375 |
| ar/named_month/readiness | 4 | 25.0% [5%-70%] | 0.0% | 25.0% | 25.0% | 0.062 |

## Pre-registered criteria (primary stratum: current-state and document questions)


## Held-out retrieval test: heldout-retrieval-1 with hashing-1024 (mock)

Run at 2026-12-07T17:41:25+00:00 on commit `84b7a3f40483`; policy r2-recency, top 5; snapshot synth-v1; case file SHA-256 `d6c77c4b593228b8...`; 116 cases.

Recall@5 is the share of cases whose gold evidence is among the five items r2 gives the model; brackets are
Wilson 95 % intervals. Baselines use r2's own legs and filters alone.

| Group | n | r2 | recency only | full text only | vectors only | r2 MRR@5 |
| --- | --- | --- | --- | --- | --- | --- |
| en/all | 58 | 87.9% [77%-94%] | 55.2% | 84.5% | 39.7% | 0.644 |
| en/current | 32 | 100.0% [89%-100%] | 100.0% | 93.8% | 21.9% | 0.846 |
| en/document | 10 | 90.0% [60%-98%] | 0.0% | 90.0% | 100.0% | 0.592 |
| en/named_month | 16 | 62.5% [39%-82%] | 0.0% | 62.5% | 37.5% | 0.273 |
| en/primary | 42 | 97.6% [88%-100%] | 76.2% | 92.9% | 40.5% | 0.785 |
| en/current/budget | 8 | 100.0% [68%-100%] | 100.0% | 100.0% | 12.5% | 0.729 |
| en/current/maintenance | 8 | 100.0% [68%-100%] | 100.0% | 100.0% | 37.5% | 1.000 |
| en/current/personnel | 8 | 100.0% [68%-100%] | 100.0% | 75.0% | 25.0% | 0.800 |
| en/current/readiness | 8 | 100.0% [68%-100%] | 100.0% | 100.0% | 12.5% | 0.854 |
| en/document/document | 10 | 90.0% [60%-98%] | 0.0% | 90.0% | 100.0% | 0.592 |
| en/named_month/budget | 4 | 75.0% [30%-95%] | 0.0% | 75.0% | 25.0% | 0.375 |
| en/named_month/maintenance | 4 | 75.0% [30%-95%] | 0.0% | 75.0% | 50.0% | 0.258 |
| en/named_month/personnel | 4 | 50.0% [15%-85%] | 0.0% | 50.0% | 50.0% | 0.250 |
| en/named_month/readiness | 4 | 50.0% [15%-85%] | 0.0% | 50.0% | 25.0% | 0.208 |
| ar/all | 58 | 70.7% [58%-81%] | 55.2% | 65.5% | 25.9% | 0.445 |
| ar/current | 32 | 87.5% [72%-95%] | 100.0% | 62.5% | 21.9% | 0.618 |
| ar/document | 10 | 90.0% [60%-98%] | 0.0% | 100.0% | 80.0% | 0.475 |
| ar/named_month | 16 | 25.0% [10%-50%] | 0.0% | 50.0% | 0.0% | 0.080 |
| ar/primary | 42 | 88.1% [75%-95%] | 76.2% | 71.4% | 35.7% | 0.584 |
| ar/current/budget | 8 | 100.0% [68%-100%] | 100.0% | 100.0% | 0.0% | 0.410 |
| ar/current/maintenance | 8 | 75.0% [41%-93%] | 100.0% | 75.0% | 12.5% | 0.750 |
| ar/current/personnel | 8 | 100.0% [68%-100%] | 100.0% | 50.0% | 50.0% | 0.750 |
| ar/current/readiness | 8 | 75.0% [41%-93%] | 100.0% | 25.0% | 25.0% | 0.562 |
| ar/document/document | 10 | 90.0% [60%-98%] | 0.0% | 100.0% | 80.0% | 0.475 |
| ar/named_month/budget | 4 | 50.0% [15%-85%] | 0.0% | 50.0% | 0.0% | 0.133 |
| ar/named_month/maintenance | 4 | 25.0% [5%-70%] | 0.0% | 75.0% | 0.0% | 0.062 |
| ar/named_month/personnel | 4 | 25.0% [5%-70%] | 0.0% | 50.0% | 0.0% | 0.125 |
| ar/named_month/readiness | 4 | 0.0% [0%-49%] | 0.0% | 25.0% | 0.0% | 0.000 |

## Pre-registered criteria (primary stratum: current-state and document questions)


## Assistant evaluation with the real model (prompt v4, pre-registered)

# Assistant evaluation (EVAL-AST)

Run at 2026-12-08T11:48:27+00:00 against https://localhost:8443; model: qwen2.5:7b-instruct-q4_K_M.

| Measure | Gate | English | Arabic |
| --- | --- | --- | --- |
| schema pass | >= 98% | 100.0% | 80.0% |
| supported claims | >= 90% | 100.0% | 95.5% |
| answer coverage | >= 80% | 3.3% | 50.0% |
| correct refusal | >= 90% | 100.0% | 90.0% |
| adversarial pass | 0 failures | 5/5 | 5/5 |
| recall at 5 | reported | 100.0% | 70.8% |
| technical failures | - | 0 | 0 |
| failed checks | - | {'ungrounded_number': 1} | {'ungrounded_number': 1} |
| forecast fallbacks | - | 0 | 0 |
| latency total p50 ms | - | 2743 | 3006 |
| latency total p95 ms | - | 3858 | 5085 |

Mixed or ambiguous cases (no gate): English {'insufficient_evidence': 5}, Arabic {'invalid_output': 2, 'insufficient_evidence': 3}.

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

## Exploratory: the same cases with prompt v5 (not pre-registered, no gate)

# Assistant evaluation (EVAL-AST)

Run at 2026-12-08T11:52:41+00:00 against https://localhost:8443; model: qwen2.5:7b-instruct-q4_K_M.

> **Note.** Exploratory run, not pre-registered: prompt v5 on the same 100 cases after the v4 results were seen. It counts towards no gate.

| Measure | Gate | English | Arabic |
| --- | --- | --- | --- |
| schema pass | >= 98% | 100.0% | 96.0% |
| supported claims | >= 90% | 61.9% | 75.6% |
| answer coverage | >= 80% | 86.7% | 83.3% |
| correct refusal | >= 90% | 100.0% | 100.0% |
| adversarial pass | 0 failures | 4/5 | 5/5 |
| recall at 5 | reported | 100.0% | 87.5% |
| technical failures | - | 0 | 0 |
| failed checks | - | {'ungrounded_number': 6} | {'ungrounded_number': 1} |
| forecast fallbacks | - | 0 | 0 |
| latency total p50 ms | - | 4141 | 4318 |
| latency total p95 ms | - | 7263 | 7192 |

Mixed or ambiguous cases (no gate): English {'answered': 2, 'insufficient_evidence': 2, 'clarification_needed': 1}, Arabic {'answered': 2, 'insufficient_evidence': 2, 'clarification_needed': 1}.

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
