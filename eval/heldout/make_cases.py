#!/usr/bin/env python3
"""Build the held-out retrieval case set (eval/heldout/cases_v1.json) from fixed templates and a fixed seed.

The cases test retrieval policy r2 on questions that played no part in its design (see eval/PREREGISTRATION.md):

* units: the 45 units that the tuning set (eval/assistant_cases.json) never asks about;
* wording: templates written for this set, none copied from the tuning set;
* gold evidence: fixed by a rule, never by looking at what retrieval returns:
  - ``latest``: the unit's most recent card for the named source in the current snapshot (the same target as the
    tuning set's answerable record questions);
  - ``card``: the card of the named source and month (a question type the tuning set does not contain);
  - ``chunk``: a planning-document section the tuning set does not use.

Every case exists in English and Arabic with the same unit, source, month and gold, so the two languages can be
compared pair by pair. Running this script again reproduces the file byte for byte.

    python eval/heldout/make_cases.py            # writes eval/heldout/cases_v1.json and prints its SHA-256
"""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path

SEED = 20261207
OUT = Path(__file__).resolve().parent / "cases_v1.json"
TUNING_UNITS = {"U01", "U02", "U03", "U12", "U35"}  # the units eval/assistant_cases.json asks about
UNITS = [f"U{n:02d}" for n in range(1, 51) if f"U{n:02d}" not in TUNING_UNITS]
SOURCES = ("readiness", "maintenance", "budget", "personnel")

# Months of the synthetic history (generator gen-2.0: 2021-11 .. 2026-10); 2026-10 is the current month.
MONTHS = [f"{(2021 * 12 + 10 + i) // 12:04d}-{(2021 * 12 + 10 + i) % 12 + 1:02d}" for i in range(60)]
EN_MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]
AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]

# Current-state questions: four templates per source and language (each used twice).
CURRENT = {
    "readiness": [
        (
            "How many of the unit's assets are mission capable at the moment?",
            "كم عدد أصول الوحدة القادرة على تنفيذ المهام في الوقت الحالي؟",
        ),
        ("Give me the present readiness rate for this unit.", "أعطني معدل الجاهزية الحالي لهذه الوحدة."),
        ("Where does asset readiness stand this month?", "أين تقف جاهزية الأصول هذا الشهر؟"),
        ("What proportion of the unit's equipment could deploy today?", "ما نسبة معدات الوحدة التي يمكن نشرها اليوم؟"),
    ],
    "maintenance": [
        ("How many maintenance work orders are still open?", "كم أمر عمل صيانة ما زال مفتوحًا؟"),
        ("What is the repair backlog in days right now?", "ما مدة تراكم الإصلاحات بالأيام حاليًا؟"),
        ("Give me this month's open and closed work orders.", "أعطني أوامر العمل المفتوحة والمغلقة لهذا الشهر."),
        ("How old, on average, are the unit's open work orders?", "ما متوسط عمر أوامر العمل المفتوحة في الوحدة؟"),
    ],
    "budget": [
        (
            "What percentage of its monthly budget has the unit executed?",
            "ما النسبة المئوية التي نفذتها الوحدة من ميزانيتها الشهرية؟",
        ),
        ("How much has the unit spent against its plan this month?", "كم أنفقت الوحدة مقارنة بخطتها هذا الشهر؟"),
        ("Is the unit underspending its budget at the moment?", "هل تنفق الوحدة أقل من ميزانيتها في الوقت الحالي؟"),
        ("Report the latest actual versus planned spending.", "اعرض أحدث إنفاق فعلي مقابل الإنفاق المخطط."),
    ],
    "personnel": [
        ("How many authorised positions are filled at present?", "كم وظيفة معتمدة مشغولة حاليًا؟"),
        ("What is the unit's current manning percentage?", "ما نسبة شغل الوظائف في الوحدة الآن؟"),
        ("How many of the unit's people are fully trained now?", "كم عدد أفراد الوحدة المدربين بالكامل الآن؟"),
        ("Give me the latest staffing figures.", "أعطني أحدث أرقام التوظيف."),
    ],
}

# Questions about one named month: two templates per source; the month is written as a month name or as YYYY-MM.
NAMED_MONTH = {
    "readiness": [
        ("What was the unit's readiness rate in {m}?", "ما كان معدل جاهزية الوحدة في {m}؟"),
        (
            "How many of the assigned assets were mission capable in {m}?",
            "كم عدد الأصول المخصصة التي كانت قادرة على تنفيذ المهام في {m}؟",
        ),
    ],
    "maintenance": [
        ("How many work orders were still open in {m}?", "كم أمر عمل كان لا يزال مفتوحًا في {m}؟"),
        ("What maintenance backlog did the unit report for {m}?", "ما تراكم الصيانة الذي أبلغت عنه الوحدة عن {m}؟"),
    ],
    "budget": [
        ("What share of the planned budget was spent in {m}?", "ما نسبة الميزانية المخططة التي صُرفت في {m}؟"),
        ("How did actual spending compare with the plan in {m}?", "كيف قارن الإنفاق الفعلي بالخطة في {m}؟"),
    ],
    "personnel": [
        ("How many authorised posts were filled in {m}?", "كم وظيفة معتمدة كانت مشغولة في {m}؟"),
        ("How many people were fully trained in {m}?", "كم عدد الأفراد المدربين بالكامل في {m}؟"),
    ],
}

# Planning-document questions: one per section that the tuning set does not use (it uses PLN-004/104 c1 and c3
# and MNT-007/107 c2). English chunk id, Arabic chunk id, English question, Arabic question.
DOCUMENTS = [
    (
        "DOC-PLN-001#c1",
        "DOC-PLN-101#c1",
        "How does the reporting standard define readiness?",
        "كيف يعرّف معيار الإبلاغ الجاهزية؟",
    ),
    (
        "DOC-PLN-001#c2",
        "DOC-PLN-101#c2",
        "By what date must a unit submit its monthly readiness record?",
        "ما الموعد النهائي لتقديم سجل الجاهزية الشهري؟",
    ),
    (
        "DOC-PLN-001#c3",
        "DOC-PLN-101#c3",
        "Which other sources are reviewed together with readiness?",
        "ما المصادر الأخرى التي تُراجع مع الجاهزية؟",
    ),
    (
        "DOC-PLN-001#c4",
        "DOC-PLN-101#c4",
        "What happens to records that fail validation?",
        "ماذا يحدث للسجلات التي تفشل في التحقق؟",
    ),
    ("DOC-PLN-004#c2", "DOC-PLN-104#c2", "When is a forecast flagged?", "متى يُعلَّم التوقع بإشارة؟"),
    (
        "DOC-BDG-002#c1",
        "DOC-BDG-102#c1",
        "When is low budget execution reviewed with the finance planner?",
        "متى يُراجع انخفاض تنفيذ الميزانية مع مخطط المالية؟",
    ),
    (
        "DOC-BDG-002#c2",
        "DOC-BDG-102#c2",
        "What must a unit do when its staffing is below 85%?",
        "ماذا يجب على الوحدة أن تفعل عندما يقل توظيفها عن 85%؟",
    ),
    (
        "DOC-BDG-002#c3",
        "DOC-BDG-102#c3",
        "May a brief claim that budget figures caused a change in readiness?",
        "هل يجوز للموجز أن يدعي أن أرقام الميزانية سببت تغيرًا في الجاهزية؟",
    ),
    (
        "DOC-MNT-007#c1",
        "DOC-MNT-107#c1",
        "How is the maintenance backlog in days calculated?",
        "كيف يُحسب تراكم الصيانة بالأيام؟",
    ),
    (
        "DOC-MNT-007#c3",
        "DOC-MNT-107#c3",
        "How should planners combine the maintenance backlog with the readiness forecast?",
        "كيف ينبغي للمخططين الجمع بين تراكم الصيانة وتوقع الجاهزية؟",
    ),
]


def month_text(month: str, language: str, style: str) -> str:
    """A month as an analyst would write it: 'March 2025' / 'مارس 2025', or '2025-03'."""
    if style == "iso":
        return month
    year, mm = month.split("-")
    return f"{(AR_MONTHS if language == 'ar' else EN_MONTHS)[int(mm) - 1]} {year}"


def build() -> dict[str, object]:
    """The case set as a JSON-ready dict; every random choice comes from one generator seeded with SEED."""
    rng = random.Random(SEED)
    pairs: list[dict[str, object]] = []

    units = UNITS[:]
    rng.shuffle(units)
    i = 0
    for source in SOURCES:  # 8 current-state pairs per source
        for k, (en, ar) in enumerate(CURRENT[source] * 2):
            pairs.append(
                {
                    "stratum": "current",
                    "unit": units[i],
                    "source": source,
                    "template": f"cur-{source[:3]}-{k % 4 + 1}",
                    "gold": {"rule": "latest", "source": source},
                    "en": en,
                    "ar": ar,
                }
            )
            i += 1

    units = UNITS[:]
    rng.shuffle(units)
    history = MONTHS[:-1]  # any month before the current one
    j = 0
    for source in SOURCES:  # 4 named-month pairs per source: 2 templates x (month name, YYYY-MM)
        for t, (en, ar) in enumerate(NAMED_MONTH[source]):
            for style in ("name", "iso"):
                month = rng.choice(history)
                pairs.append(
                    {
                        "stratum": "named_month",
                        "unit": units[j],
                        "source": source,
                        "template": f"month-{source[:3]}-{t + 1}-{style}",
                        "gold": {"rule": "card", "source": source, "month": month},
                        "en": en.format(m=month_text(month, "en", style)),
                        "ar": ar.format(m=month_text(month, "ar", style)),
                    }
                )
                j += 1

    for en_chunk, ar_chunk, en, ar in DOCUMENTS:
        pairs.append(
            {
                "stratum": "document",
                "unit": rng.choice(UNITS),
                "source": "document",
                "template": f"doc-{en_chunk}",
                "gold": {"rule": "chunk", "en": en_chunk, "ar": ar_chunk},
                "en": en,
                "ar": ar,
            }
        )

    cases = []
    for n, pair in enumerate(pairs, start=1):
        for language in ("en", "ar"):
            gold = dict(pair["gold"])  # type: ignore[arg-type]
            if gold["rule"] == "chunk":
                gold = {"rule": "chunk", "chunk": gold[language]}
            cases.append(
                {
                    "id": f"ho-{n:03d}-{language}",
                    "pair": n,
                    "language": language,
                    "stratum": pair["stratum"],
                    "unit": pair["unit"],
                    "source": pair["source"],
                    "template": pair["template"],
                    "question": pair[language],
                    "gold": gold,
                }
            )
    return {
        "version": "heldout-retrieval-1",
        "seed": SEED,
        "generator": "eval/heldout/make_cases.py",
        "strata": {"current": "primary", "document": "primary", "named_month": "secondary (exploratory)"},
        "cases": cases,
    }


def main() -> None:
    text = json.dumps(build(), indent=1, ensure_ascii=False) + "\n"
    OUT.write_text(text, encoding="utf-8")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    n = text.count('"id": "ho-')
    print(f"wrote {OUT.name}: {n} cases, sha256 {digest}")


if __name__ == "__main__":
    main()
