# Held-out retrieval test: heldout-retrieval-1 with hashing-1024 (mock)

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

| Language | Criterion | Value | Result |
| --- | --- | --- | --- |
| EN | HO-1: r2 recall@5 >= 0.80 | 97.6% | pass |
| EN | HO-2: r2 recall@5 >= tuned 0.958 - 0.10 | 97.6% | pass |
| EN | HO-3: r2 recall@5 >= best single-leg baseline | 97.6% (best baseline 92.9%) | pass |
| AR | HO-1: r2 recall@5 >= 0.80 | 88.1% | pass |
| AR | HO-2: r2 recall@5 >= tuned 0.750 - 0.10 | 88.1% | pass |
| AR | HO-3: r2 recall@5 >= best single-leg baseline | 88.1% (best baseline 76.2%) | pass |

English-Arabic pairs (r2): both found 40, English only 11, Arabic only 1, neither 6. Degraded retrievals: 0. Unresolved gold ids: 0. r2 retrieval time per case: median 11 ms, max 27 ms.

## Misses (r2)

| Case | Stratum | Gold | r2 top five |
| --- | --- | --- | --- |
| ho-001-ar | current | EV-RDY-U42-2026-10 | EV-PER-U42-2026-10, DOC-MNT-107#c2, DOC-BDG-102#c1, DOC-PLN-101#c1, EV-BDG-U42-2026-10 |
| ho-004-ar | current | EV-RDY-U28-2026-10 | DOC-BDG-102#c2, EV-PER-U28-2026-10, DOC-MNT-107#c2, EV-BDG-U28-2026-10, EV-MNT-U28-2026-10 |
| ho-010-ar | current | EV-MNT-U39-2026-10 | DOC-MNT-107#c2, DOC-MNT-107#c1, DOC-MNT-107#c3, DOC-BDG-102#c3, EV-PER-U39-2026-10 |
| ho-014-ar | current | EV-MNT-U32-2026-10 | DOC-MNT-107#c2, DOC-MNT-107#c1, DOC-MNT-107#c3, DOC-BDG-102#c3, EV-PER-U32-2026-10 |
| ho-033-en | named_month | EV-RDY-U21-2022-01 | EV-RDY-U21-2022-12, EV-RDY-U21-2022-11, EV-RDY-U21-2022-10, EV-RDY-U21-2022-06, EV-RDY-U21-2026-10 |
| ho-033-ar | named_month | EV-RDY-U21-2022-01 | DOC-BDG-102#c3, DOC-PLN-104#c1, EV-RDY-U21-2022-05, EV-RDY-U21-2022-06, DOC-PLN-101#c1 |
| ho-034-ar | named_month | EV-RDY-U14-2024-04 | EV-RDY-U14-2024-12, EV-RDY-U14-2024-06, EV-RDY-U14-2024-07, DOC-BDG-102#c3, EV-RDY-U14-2024-05 |
| ho-035-en | named_month | EV-RDY-U31-2025-02 | DOC-PLN-001#c1, DOC-PLN-001#c2, EV-RDY-U31-2025-10, EV-RDY-U31-2025-12, EV-RDY-U31-2025-05 |
| ho-035-ar | named_month | EV-RDY-U31-2025-02 | DOC-PLN-101#c2, EV-PER-U31-2026-10, DOC-PLN-101#c1, DOC-BDG-102#c1, DOC-MNT-107#c2 |
| ho-036-ar | named_month | EV-RDY-U07-2025-07 | DOC-PLN-101#c2, DOC-PLN-101#c1, DOC-MNT-107#c2, DOC-BDG-102#c1, EV-RDY-U07-2025-08 |
| ho-037-en | named_month | EV-MNT-U32-2022-10 | EV-MNT-U32-2022-11, EV-MNT-U32-2022-12, EV-MNT-U32-2022-08, EV-MNT-U32-2022-06, EV-MNT-U32-2022-09 |
| ho-037-ar | named_month | EV-MNT-U32-2022-10 | EV-MNT-U32-2026-10, DOC-PLN-101#c2, DOC-MNT-107#c2, EV-MNT-U32-2022-06, DOC-MNT-107#c1 |
| ho-039-ar | named_month | EV-MNT-U43-2023-07 | DOC-MNT-107#c1, DOC-MNT-107#c2, DOC-BDG-102#c1, EV-MNT-U43-2023-10, EV-MNT-U43-2023-09 |
| ho-040-ar | named_month | EV-MNT-U50-2026-06 | DOC-MNT-107#c1, EV-RDY-U50-2026-10, EV-MNT-U50-2026-07, EV-MNT-U50-2026-10, DOC-MNT-107#c2 |
| ho-043-en | named_month | EV-BDG-U36-2022-08 | DOC-BDG-002#c1, DOC-MNT-007#c3, EV-MNT-U36-2022-10, DOC-BDG-002#c2, EV-MNT-U36-2022-11 |
| ho-043-ar | named_month | EV-BDG-U36-2022-08 | DOC-BDG-102#c1, EV-RDY-U36-2022-04, DOC-BDG-102#c3, DOC-PLN-101#c1, DOC-MNT-107#c3 |
| ho-044-ar | named_month | EV-BDG-U23-2025-10 | DOC-BDG-102#c1, EV-RDY-U23-2025-11, EV-RDY-U23-2025-12, EV-RDY-U23-2025-10, EV-RDY-U23-2025-09 |
| ho-045-en | named_month | EV-PER-U18-2022-01 | EV-PER-U18-2026-10, EV-PER-U18-2022-10, EV-PER-U18-2022-09, EV-PER-U18-2022-07, EV-PER-U18-2022-06 |
| ho-045-ar | named_month | EV-PER-U18-2022-01 | EV-PER-U18-2026-10, EV-PER-U18-2022-12, DOC-BDG-102#c3, DOC-PLN-104#c1, EV-PER-U18-2026-09 |
| ho-047-en | named_month | EV-PER-U27-2025-04 | EV-PER-U27-2026-10, EV-PER-U27-2025-11, EV-PER-U27-2025-12, EV-PER-U27-2025-09, EV-PER-U27-2025-10 |
| ho-047-ar | named_month | EV-PER-U27-2025-04 | EV-PER-U27-2026-10, EV-PER-U27-2025-12, DOC-BDG-102#c2, EV-PER-U27-2025-06, EV-PER-U27-2026-09 |
| ho-048-ar | named_month | EV-PER-U47-2022-10 | EV-PER-U47-2026-10, EV-PER-U47-2022-09, EV-PER-U47-2022-06, DOC-BDG-102#c2, EV-PER-U47-2022-02 |
| ho-050-ar | document | DOC-PLN-101#c2 | DOC-BDG-102#c3, DOC-PLN-104#c1, EV-RDY-U50-2026-09, EV-RDY-U50-2026-10, EV-BDG-U50-2026-10 |
| ho-057-en | document | DOC-MNT-007#c1 | EV-MNT-U15-2026-10, DOC-PLN-001#c3, DOC-MNT-007#c2, EV-MNT-U15-2026-05, EV-MNT-U15-2026-07 |
