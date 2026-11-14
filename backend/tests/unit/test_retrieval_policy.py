"""Retrieval policy r2: which questions get the 12-month window, and where the window starts."""

from datetime import date

import pytest

from rfa.ai.retrieval import names_a_period, rrf, window_start


@pytest.mark.parametrize(
    "question",
    [
        "What was readiness in 2023?",
        "Readiness in 2025-03 for this unit",
        "How did maintenance look in March?",
        "Compare with last year",
        "ما الجاهزية في مارس؟",
        "قارن بالعام الماضي",
    ],
)
def test_questions_naming_a_period_search_the_full_history(question):
    assert names_a_period(question)


@pytest.mark.parametrize(
    "question",
    [
        "How many assets were ready in the latest month?",
        "What is the 6-month readiness forecast?",
        "Is staffing against authorised posts a risk?",
        "May I see the backlog?",  # 'May' as a verb is a false positive we accept: the full history is still searched
        "كم عدد الأصول الجاهزة في آخر شهر؟",
    ],
)
def test_other_questions_use_the_recent_window(question):
    if question.startswith("May I"):
        assert names_a_period(question)
    else:
        assert not names_a_period(question)


def test_window_starts_eleven_months_before_the_latest_month():
    assert window_start(date(2026, 10, 1)) == date(2025, 11, 1)
    assert window_start(date(2026, 1, 1), months=3) == date(2025, 11, 1)
    assert window_start(None) is None


def test_an_item_found_by_more_legs_ranks_first():
    assert rrf([["a", "b"], ["b"], ["c", "b"]])[0] == "b"
