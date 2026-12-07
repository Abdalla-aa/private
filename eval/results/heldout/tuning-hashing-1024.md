# Held-out retrieval test: eval-ast-1.0 (gold items only) with hashing-1024 (mock)

Run at 2026-12-07T17:41:00+00:00 on commit `9c792757e50d` (uncommitted changes); policy r2-recency, top 5; snapshot synth-v1; case file SHA-256 `3c9b664782df340d...`; 48 cases.

Recall@5 is the share of cases whose gold evidence is among the five items r2 gives the model; brackets are
Wilson 95 % intervals. Baselines use r2's own legs and filters alone.

| Group | n | r2 | recency only | full text only | vectors only | r2 MRR@5 |
| --- | --- | --- | --- | --- | --- | --- |
| en/all | 24 | 95.8% [80%-99%] | 87.5% | 100.0% | 12.5% | 0.851 |
| en/tuning | 24 | 95.8% [80%-99%] | 87.5% | 100.0% | 12.5% | 0.851 |
| en/tuning/card | 21 | 100.0% [85%-100%] | 100.0% | 100.0% | 4.8% | 0.932 |
| en/tuning/document | 3 | 66.7% [21%-94%] | 0.0% | 100.0% | 66.7% | 0.278 |
| ar/all | 24 | 75.0% [55%-88%] | 87.5% | 66.7% | 4.2% | 0.650 |
| ar/tuning | 24 | 75.0% [55%-88%] | 87.5% | 66.7% | 4.2% | 0.650 |
| ar/tuning/card | 21 | 85.7% [65%-95%] | 100.0% | 71.4% | 4.8% | 0.743 |
| ar/tuning/document | 3 | 0.0% [0%-56%] | 0.0% | 33.3% | 0.0% | 0.000 |

English-Arabic pairs (r2): both found 0, English only 0, Arabic only 0, neither 0. Degraded retrievals: 0. Unresolved gold ids: 0. r2 retrieval time per case: median 11 ms, max 20 ms.

## Misses (r2)

| Case | Stratum | Gold | r2 top five |
| --- | --- | --- | --- |
| en-ans-29 | tuning | DOC-PLN-004#c3 | DOC-PLN-004#c2, DOC-MNT-007#c3, EV-BDG-U35-2026-10, DOC-PLN-004#c1, DOC-MNT-007#c2 |
| ar-ans-09 | tuning | EV-RDY-U35-2026-10 | DOC-PLN-101#c2, EV-PER-U35-2026-10, DOC-PLN-101#c1, DOC-BDG-102#c3, DOC-MNT-107#c2 |
| ar-ans-14 | tuning | EV-RDY-U35-2026-10 | EV-BDG-U35-2026-10, DOC-PLN-101#c1, DOC-PLN-101#c2, DOC-PLN-101#c3, DOC-BDG-102#c3 |
| ar-ans-22 | tuning | EV-BDG-U03-2026-10 | DOC-BDG-102#c1, EV-PER-U03-2026-10, DOC-PLN-101#c3, DOC-PLN-101#c4, EV-RDY-U03-2026-10 |
| ar-ans-28 | tuning | DOC-PLN-104#c1 | EV-RDY-U12-2026-10, EV-PER-U12-2026-10, DOC-MNT-107#c2, DOC-PLN-101#c1, DOC-MNT-107#c1 |
| ar-ans-29 | tuning | DOC-PLN-104#c3 | DOC-PLN-104#c2, DOC-MNT-107#c3, DOC-PLN-104#c1, DOC-MNT-107#c1, EV-RDY-U35-2026-10 |
| ar-ans-30 | tuning | DOC-MNT-107#c2 | EV-MNT-U01-2026-10, EV-MNT-U01-2026-07, EV-MNT-U01-2026-09, EV-MNT-U01-2026-06, EV-MNT-U01-2026-08 |
