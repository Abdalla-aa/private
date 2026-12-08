# Held-out retrieval test: heldout-retrieval-1 with bge-m3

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

| Language | Criterion | Value | Result |
| --- | --- | --- | --- |
| EN | HO-1: r2 recall@5 >= 0.80 | 97.6% | pass |
| EN | HO-2: r2 recall@5 >= tuned 0.958 - 0.10 | 97.6% | pass |
| EN | HO-3: r2 recall@5 >= best single-leg baseline | 97.6% (best baseline 92.9%) | pass |
| AR | HO-1: r2 recall@5 >= 0.80 | 95.2% | pass |
| AR | HO-2: r2 recall@5 >= tuned 0.750 - 0.10 | 95.2% | pass |
| AR | HO-3: r2 recall@5 >= best single-leg baseline | 95.2% (best baseline 76.2%) | pass |

English-Arabic pairs (r2): both found 49, English only 6, Arabic only 1, neither 2. Degraded retrievals: 0. Unresolved gold ids: 0. r2 retrieval time per case: median 17 ms, max 66 ms.

## Misses (r2)

| Case | Stratum | Gold | r2 top five |
| --- | --- | --- | --- |
| ho-004-ar | current | EV-RDY-U28-2026-10 | EV-BDG-U28-2026-10, DOC-PLN-101#c1, DOC-BDG-102#c2, DOC-PLN-104#c1, DOC-MNT-107#c2 |
| ho-008-ar | current | EV-RDY-U21-2026-10 | EV-MNT-U21-2026-10, DOC-PLN-101#c1, DOC-BDG-102#c2, DOC-PLN-104#c1, DOC-MNT-107#c2 |
| ho-033-ar | named_month | EV-RDY-U21-2022-01 | EV-RDY-U21-2022-12, DOC-PLN-104#c1, EV-RDY-U21-2022-11, EV-RDY-U21-2022-02, EV-RDY-U21-2022-09 |
| ho-035-ar | named_month | EV-RDY-U31-2025-02 | DOC-PLN-101#c1, DOC-PLN-101#c2, DOC-MNT-107#c2, DOC-PLN-104#c1, EV-MNT-U31-2025-12 |
| ho-036-en | named_month | EV-RDY-U07-2025-07 | DOC-PLN-001#c1, DOC-PLN-001#c2, EV-RDY-U07-2025-08, EV-RDY-U07-2025-11, EV-RDY-U07-2025-12 |
| ho-036-ar | named_month | EV-RDY-U07-2025-07 | DOC-PLN-101#c1, DOC-PLN-101#c2, DOC-MNT-107#c2, EV-BDG-U07-2025-07, DOC-PLN-104#c1 |
| ho-039-ar | named_month | EV-MNT-U43-2023-07 | DOC-MNT-107#c1, DOC-MNT-107#c2, EV-MNT-U43-2023-08, EV-MNT-U43-2023-09, EV-MNT-U43-2023-12 |
| ho-045-en | named_month | EV-PER-U18-2022-01 | EV-PER-U18-2022-12, EV-PER-U18-2022-11, EV-PER-U18-2022-10, EV-PER-U18-2022-09, EV-PER-U18-2026-10 |
| ho-045-ar | named_month | EV-PER-U18-2022-01 | EV-PER-U18-2022-12, EV-PER-U18-2022-11, EV-PER-U18-2022-10, EV-PER-U18-2026-10, EV-PER-U18-2022-05 |
| ho-047-ar | named_month | EV-PER-U27-2025-04 | EV-PER-U27-2025-10, EV-PER-U27-2025-05, EV-PER-U27-2025-11, EV-PER-U27-2025-12, EV-PER-U27-2025-08 |
| ho-057-en | document | DOC-MNT-007#c1 | EV-MNT-U15-2026-10, DOC-MNT-007#c2, DOC-PLN-001#c3, EV-MNT-U15-2026-07, EV-MNT-U15-2026-05 |
