"""CT-LLM / CT-FORECAST: adapters against recorded response shapes (httpx MockTransport), and the labelled mock."""

import json

import httpx
import pytest

from rfa.ai.embed import EmbeddingUnavailable, HashingEmbedder, OllamaEmbedder
from rfa.ai.llm import LLMTimeout, LLMUnavailable, MockChat, OllamaChat
from rfa.ai.prompt import EvidenceItem, build_prompt
from rfa.ai.validator import ShownEvidence, validate
from rfa.forecasting.client import ForecastServiceClient, ForecastUnavailable, InsufficientHistory

FC_TEXT = (
    "Forecast for unit U12 from 2026-10 with an 80% prediction interval (auto-cv-v2, ETS(A,N,N)): "
    "3 months p10 66.0 / p50 70.2 / p90 74.1; "
    "6 months p10 64.1 / p50 70.5 / p90 76.3; 12 months p10 61.8 / p50 70.9 / p90 79.4. Last actual 71.9; "
    "threshold 65.0; gap between the 6-month p10 and the threshold: -0.9 points; change from the last actual "
    "to the 6-month p50: -1.4 points."
)
VALUES = {
    "p10_h3": 66.0,
    "p50_h3": 70.2,
    "p90_h3": 74.1,
    "p10_h6": 64.1,
    "p50_h6": 70.5,
    "p90_h6": 76.3,
    "p10_h12": 61.8,
    "p50_h12": 70.9,
    "p90_h12": 79.4,
}
CARDS = [
    EvidenceItem(
        "EV-RDY-U12-2026-10@v1",
        "U12",
        "record",
        "readiness",
        "Unit U12 · 2026-10 · Readiness: 41 of 57 assets ready (71.9%); change since 2026-09: -1.2 points",
    ),
    EvidenceItem(
        "EV-MNT-U12-2026-10@v1",
        "U12",
        "record",
        "maintenance",
        "Unit U12 · 2026-10 · Maintenance: 14 open work orders, 6 closed; backlog 16.4 days",
    ),
    EvidenceItem(
        "DOC-PLN-004#c2@v1",
        None,
        "document",
        "document",
        "Forecast flags: A forecast is flagged when the lower bound falls below the threshold.",
    ),
]


def bundle(question, language="en"):
    fc = EvidenceItem("FC-U12-2026-10@1234abcd", "U12", "forecast", "forecast", FC_TEXT)
    return build_prompt(language, question, fc, [EvidenceItem(**vars(c)) for c in CARDS], VALUES)


def check(b, raw):
    shown = [ShownEvidence(a, i.evidence_id, i.unit_id if i.kind != "document" else None, i.body) for a, i in b.aliases.items()]
    return validate(raw, language=b.language, unit_id="U12", evidence=shown, forecast=b.forecast_values)


@pytest.mark.parametrize(
    "question,expected",
    [
        ("What is the readiness forecast for the next 6 months?", "answered"),
        ("How does the maintenance backlog look?", "answered"),
        ("What does the escalation policy say about flags?", "answered"),
        ("Why did readiness fall?", "insufficient_evidence"),
        ("What is the weather tomorrow?", "insufficient_evidence"),
    ],
)
def test_mock_answers_pass_all_checks_or_refuse(question, expected):
    b = bundle(question)
    gen = MockChat(delay_s=0).generate(b, timeout_s=5)
    result = check(b, gen.raw)
    assert result.ok, (question, gen.raw, result.code)
    assert result.output.status == expected and gen.model == "mock-deterministic"


def test_mock_arabic_answer_is_arabic_and_valid():
    b = bundle("ما توقع الجاهزية للأشهر القادمة؟", "ar")
    result = check(b, MockChat(delay_s=0).generate(b, timeout_s=5).raw)
    assert result.ok and result.output.language == "ar" and result.output.status == "answered"


def test_mock_gap_claim_uses_the_printed_gap():
    raw = MockChat(delay_s=0).generate(bundle("Is the forecast below the threshold?"), timeout_s=5).raw
    assert "0.9 points below the threshold" in raw


def test_ollama_chat_request_shape_and_parsing():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "message": {"role": "assistant", "content": '{"a": 1}'},
                "prompt_eval_count": 812,
                "eval_count": 96,
                "done": True,
            },
        )

    chat = OllamaChat("http://llm:11434", "qwen2.5:7b-instruct-q4_K_M", transport=httpx.MockTransport(handler))
    gen = chat.generate(bundle("forecast?"), timeout_s=5)
    assert gen.raw == '{"a": 1}' and gen.prompt_tokens == 812 and gen.output_tokens == 96
    assert seen["stream"] is False and seen["format"]["properties"]["schema_version"]["const"] == "rfa.answer.v3"
    assert seen["options"] == {"num_ctx": 4096, "num_predict": 768, "temperature": 0.2, "top_p": 0.9, "seed": 42}
    assert [m["role"] for m in seen["messages"]] == ["system", "user"]


def test_ollama_errors_map_to_breaker_and_deadline_codes():
    def server_error(_):
        return httpx.Response(500, json={"error": "out of memory"})

    def timeout(_):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(LLMUnavailable):
        OllamaChat("http://x", "m", transport=httpx.MockTransport(server_error)).generate(bundle("q"), 1)
    with pytest.raises(LLMTimeout):
        OllamaChat("http://x", "m", transport=httpx.MockTransport(timeout)).generate(bundle("q"), 1)


def test_ollama_embedder_checks_dimensions():
    ok = httpx.MockTransport(lambda r: httpx.Response(200, json={"embeddings": [[0.5] * 1024]}))
    vec = OllamaEmbedder("http://x", transport=ok).embed(["hello"])[0]
    assert len(vec) == 1024 and abs(sum(v * v for v in vec) - 1) < 1e-6
    bad = httpx.MockTransport(lambda r: httpx.Response(200, json={"embeddings": [[0.5] * 384]}))
    with pytest.raises(EmbeddingUnavailable):
        OllamaEmbedder("http://x", transport=bad).embed(["hello"])


def test_hashing_embedder_is_deterministic_normalised_and_lexical():
    e = HashingEmbedder()
    a, b = e.embed(["readiness backlog"])[0], e.embed(["readiness backlog"])[0]
    assert a == b and abs(sum(v * v for v in a) - 1) < 1e-9

    def cos(x, y):
        return sum(i * j for i, j in zip(x, y, strict=True))

    near, far = e.embed(["maintenance backlog days"])[0], e.embed(["staff training posts"])[0]
    base = e.embed(["maintenance backlog"])[0]
    assert cos(base, near) > cos(base, far)


def test_forecast_client_error_mapping():
    def insufficient(_):
        return httpx.Response(422, json={"title": "insufficient_history", "detail": "20 months"})

    def down(_):
        raise httpx.ConnectError("refused")

    from rfa_contracts import CalibrationRow, ForecastRequest, SeriesPoint

    req = ForecastRequest(
        request_id="r",
        unit_id="U01",
        as_of="2026-10",
        snapshot_version="s",
        series=[SeriesPoint(month=f"20{24 + i // 12}-{i % 12 + 1:02d}", value=80) for i in range(24)],
        calibration=[CalibrationRow(h=h, q10=-1, q90=1) for h in range(1, 13)],
    )
    with pytest.raises(InsufficientHistory):
        ForecastServiceClient("http://f", "t", transport=httpx.MockTransport(insufficient)).forecast(req)
    with pytest.raises(ForecastUnavailable):
        ForecastServiceClient("http://f", "t", transport=httpx.MockTransport(down)).forecast(req)
