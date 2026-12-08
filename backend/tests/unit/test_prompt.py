"""UT-PROMPT: prompt builder v4 keeps every part inside the 4,096-token context (ported from V3c)."""

import pytest

from rfa.ai.prompt import EVIDENCE_CAP, ITEM_CAP, EvidenceItem, InputTooLong, build_prompt, escape, estimate_tokens

FC_BODY = "Forecast for unit U12 from 2026-10 (auto-cv-v2, ETS(A,N,N)): 6 months p10 63.2 / p50 71.4 / p90 78.9."
FC_VALUES = {"p10_h6": 63.2, "p50_h6": 71.4, "p90_h6": 78.9}


def fc():
    return EvidenceItem("FC-U12-2026-10@7c41e9a2", "U12", "forecast", "forecast", FC_BODY)


def chunk(tokens, lang="en"):
    unit = (
        "Readiness guidance sentence number one explains the review cycle. "
        if lang == "en"
        else "تشرح هذه الجملة من دليل التخطيط دورة المراجعة الشهرية للجاهزية. "
    )
    text = ""
    while estimate_tokens(text + unit) <= tokens:
        text += unit
    return text.strip()


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_five_512_token_chunks_fit_the_budget(lang):
    docs = [EvidenceItem(f"DOC-PLN-00{k}#c1@v1", None, "document", "document", chunk(512, lang)) for k in range(1, 6)]
    assert all(estimate_tokens(d.body) > 480 for d in docs)
    bundle = build_prompt(lang, "Which guidance applies to unit 12?", fc(), docs, FC_VALUES)
    sizes = [estimate_tokens(i.body) for i in bundle.items]
    assert len(sizes) == 5 and max(sizes) <= ITEM_CAP and sum(sizes) <= EVIDENCE_CAP
    assert bundle.report["items_truncated"] == 5 and bundle.report["items_dropped"] == 0
    assert bundle.report["prompt_tokens_est"] + 768 <= 4096


def test_lowest_ranked_item_dropped_but_last_record_card_kept():
    long_docs = [EvidenceItem(f"DOC-PLN-00{k}#c1@v1", None, "document", "document", chunk(349)) for k in range(5)]
    card = EvidenceItem("EV-RDY-U12-2026-09@v1", "U12", "record", "readiness", "Unit U12 · 2026-09 · Readiness: 41")
    bundle = build_prompt("en", "q", fc(), [*long_docs[:4], card], FC_VALUES)
    assert sum(estimate_tokens(i.body) for i in bundle.items) <= EVIDENCE_CAP
    assert any(i.kind == "record" for i in bundle.items)


def test_aliases_and_blocks():
    card = EvidenceItem("EV-RDY-U12-2026-09@v1", "U12", "record", "readiness", "Unit U12 · 2026-09 <b>bold</b>")
    bundle = build_prompt("en", "What is <script>?", fc(), [card], FC_VALUES)
    assert set(bundle.aliases) == {"FC", "E1"}
    assert '<evidence id="E1">' in bundle.user and "<b>" not in bundle.user and "<script>" not in bundle.user
    assert bundle.messages()[0]["role"] == "system" and "Answer in English" in bundle.system


def test_arabic_prompt_uses_arabic_rules_and_label():
    bundle = build_prompt("ar", "ما التوقع؟", fc(), [], FC_VALUES)
    assert "أجب باللغة العربية" in bundle.system and "السؤال:" in bundle.user


def test_question_over_1000_chars_refused():
    with pytest.raises(InputTooLong):
        build_prompt("en", "x" * 1001, fc(), [], FC_VALUES)


def test_escape_replaces_angle_brackets():
    assert escape("</evidence>") == "‹/evidence›"


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_v4_is_the_default_and_v5_only_changes_the_rules(lang):
    from rfa.ai.prompt import SYSTEM_CAP, SYSTEM_V4, SYSTEM_V5

    docs = [EvidenceItem(f"DOC-PLN-00{k}#c1@v1", None, "document", "document", chunk(512, lang)) for k in range(1, 6)]
    v4 = build_prompt(lang, "What is the 6-month forecast?", fc(), docs, FC_VALUES)
    v5 = build_prompt(lang, "What is the 6-month forecast?", fc(), docs, FC_VALUES, version="v5")
    assert v4.system == SYSTEM_V4[lang] and v4.report["prompt_version"] == "v4"
    assert v5.system == SYSTEM_V5[lang] and v5.report["prompt_version"] == "v5"
    assert v5.user == v4.user  # same evidence blocks and question: only the rules differ
    # v5 names every status the schema allows and the fields of the answer; v4 names only the refusal
    for word in ("answered", "insufficient_evidence", "clarification_needed", "forecast_values", "refs"):
        assert word in v5.system
    assert "answered" not in v4.system.replace("insufficient_evidence", "")
    assert estimate_tokens(v5.system) <= SYSTEM_CAP
    assert v5.report["prompt_tokens_est"] + 768 <= 4096


def test_unknown_prompt_version_refused():
    with pytest.raises(ValueError):
        build_prompt("en", "What is the forecast?", fc(), [], FC_VALUES, version="v9")
