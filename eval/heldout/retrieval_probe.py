"""Container side of the held-out retrieval test: runs inside the running ``worker`` container.

``heldout_eval.py`` sends this file on standard input to ``docker compose exec -T worker python -``, with a first
line that defines ``PAYLOAD_JSON`` (the cases). It uses exactly what the worker uses for a job: the worker's
database role and unit scope, the configured embedder (hashing stand-in or bge-m3) and ``rfa.ai.retrieval``.

For every case it records the top five of policy r2 (the production ``retrieve``) and of three simple baselines
built from r2's own legs with the same filters: recency only (the unit's latest card per source), full text only
(any-word ``ts_rank``) and vectors only (card and document vectors fused by RRF). It also resolves the case's gold
evidence id by its rule. It reads only; it writes nothing. Output: one JSON document on standard output.

No ``from __future__`` import here: the payload line is prepended to this file, and Python 3.13 needs none.
"""

import json
import sys
import time
from typing import Any

from rfa.ai import retrieval as r
from rfa.ai.factory import make_embedder
from rfa.config import get_settings
from rfa.db import Database
from rfa.repositories import data as data_repo
from rfa.repositories import evidence as evidence_repo

PAYLOAD_JSON: str = globals().get("PAYLOAD_JSON", "")  # set by the first line of the input


def base(evidence_id: str) -> str:
    """An evidence id without its version suffix: ``EV-RDY-U07-2026-10@v1`` -> ``EV-RDY-U07-2026-10``."""
    return evidence_id.split("@", 1)[0]


def resolve_gold(conn: Any, case: dict[str, Any], snapshot: str) -> str | None:
    """The gold evidence base id from the case's rule (never from what retrieval returned)."""
    rule = case["gold"]
    if rule["rule"] == "latest":
        rows = evidence_repo.latest_cards(conn, unit_id=case["unit"], snapshot=snapshot)
        hits = [row["evidence_id"] for row in rows if row["source"] == rule["source"]]
        return base(hits[0]) if hits else None
    if rule["rule"] == "card":
        code = {"readiness": "RDY", "budget": "BDG", "maintenance": "MNT", "personnel": "PER"}[rule["source"]]
        return f"EV-{code}-{case['unit']}-{rule['month']}"
    if rule["rule"] == "chunk":
        return str(rule["chunk"])
    if rule["rule"] == "id":  # tuning-set cases carry the id itself
        return base(str(rule["id"]))
    raise ValueError(f"unknown gold rule {rule}")


def baselines(conn: Any, embedder: Any, case: dict[str, Any], snapshot: str) -> dict[str, list[str]]:
    """Top five of each single-leg baseline, with r2's own filters (unit, language, 12-month window rule)."""
    question, unit, language = case["question"], case["unit"], case["language"]
    vector = embedder.embed([question], timeout_s=30.0)[0]
    since = None
    if not r.names_a_period(question):
        since = r.window_start(evidence_repo.latest_month(conn, unit_id=unit, snapshot=snapshot))
    scope = r._Scope(unit, snapshot, language, embedder.name)
    items: dict[str, Any] = {}
    leg_a, leg_b = r._vector_legs(conn, scope, vector, since, items)
    leg_c = r._text_leg(conn, scope, question, since, items)
    leg_d = [
        row["evidence_id"]
        for row in evidence_repo.latest_cards_ranked(
            conn, unit_id=unit, snapshot=snapshot, language=language, vector=vector, embed_model=embedder.name
        )
    ]
    return {
        "recency_only": leg_d[: r.TOP_K],
        "text_only": leg_c[: r.TOP_K],
        "vector_only": r.rrf([leg_a, leg_b])[: r.TOP_K],
    }


def main() -> int:
    payload = json.loads(PAYLOAD_JSON)
    settings = get_settings()
    db = Database(settings.dsn("worker"), name="eval-heldout", min_size=1, max_size=2)
    db.open()
    embedder = make_embedder(settings)
    out: dict[str, Any] = {"embedder": embedder.name, "policy": r.POLICY, "top_k": r.TOP_K, "cases": []}
    for case in payload["cases"]:
        with db.tx([case["unit"]]) as conn:  # the same unit scope the worker sets for a job
            if "snapshot" not in out:
                snapshot = data_repo.current_snapshot(conn)
                out["snapshot"] = snapshot["snapshot_version"] if snapshot else None
                out["index_version"] = evidence_repo.index_version(conn)
            gold = resolve_gold(conn, case, out["snapshot"])
            t0 = time.perf_counter()
            found = r.retrieve(
                conn,
                embedder,
                unit_id=case["unit"],
                snapshot=out["snapshot"],
                language=case["language"],
                question=case["question"],
                seconds_left=40.0,
            )
            ms = round((time.perf_counter() - t0) * 1000)
            row = {
                "id": case["id"],
                "gold": gold,
                "r2": [it.evidence_id for it in found.items],
                "r2_degraded": found.degraded,
                "r2_legs": found.legs,
                "r2_ms": ms,
            }
            row.update(baselines(conn, embedder, case, out["snapshot"]))
        out["cases"].append(row)
    db.close()
    json.dump(out, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
