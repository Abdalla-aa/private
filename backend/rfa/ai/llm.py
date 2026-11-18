"""Chat model adapters (I10): Ollama with JSON-schema output, and a labelled deterministic mock.

The mock is a template answer generator, not a language model: it copies numbers from the forecast card and the
retrieved cards into fixed sentences. It lets the whole job pipeline (admission, retrieval, the 8 checks, briefs,
four-eyes approval) run on machines without a GPU, and every result it produces is labelled
``mock-deterministic`` in the API and the UI. Quality numbers for the assistant come only from real-model runs.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Protocol

import httpx

from rfa.ai.prompt import EvidenceItem, PromptBundle
from rfa.ai.validator import answer_schema


class LLMUnavailable(RuntimeError):
    """Connection refused, HTTP error or unusable response: counts towards the circuit breaker."""


class LLMTimeout(RuntimeError):
    """The deadline-derived timeout elapsed."""


@dataclass
class Generation:
    """One model response: raw text, model name, duration and the token counts the model reported."""

    raw: str
    model: str
    duration_ms: int
    prompt_tokens: int | None = None
    output_tokens: int | None = None


class ChatModel(Protocol):
    """A model that answers a prompt bundle with JSON text; ``is_mock`` marks the deterministic stand-in."""

    name: str
    is_mock: bool

    def generate(self, bundle: PromptBundle, timeout_s: float) -> Generation:
        """Answer the bundle within ``timeout_s``; raises LLMTimeout or LLMUnavailable."""
        ...


class OllamaChat:
    """``POST /api/chat`` with ``stream: false`` and ``format`` = the rfa.answer.v3 JSON Schema (D.2.1)."""

    is_mock = False

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        num_ctx: int = 4096,
        num_predict: int = 768,
        temperature: float = 0.2,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.name = model
        self.options = {"num_ctx": num_ctx, "num_predict": num_predict, "temperature": temperature, "top_p": 0.9, "seed": 42}
        self._transport = transport
        self._schema = answer_schema()

    def generate(self, bundle: PromptBundle, timeout_s: float) -> Generation:
        """Call Ollama with the answer schema as the required output format and a fixed seed; raw text is returned
        unchecked.
        """
        payload = {
            "model": self.name,
            "stream": False,
            "format": self._schema,
            "options": self.options,
            "messages": bundle.messages(),
        }
        start = time.perf_counter()
        try:
            with httpx.Client(base_url=self.base_url, timeout=timeout_s, transport=self._transport) as client:
                res = client.post("/api/chat", json=payload)
        except httpx.TimeoutException as exc:
            raise LLMTimeout(f"generation exceeded {timeout_s:.1f} s") from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailable(str(exc)) from exc
        if res.status_code >= 400:
            raise LLMUnavailable(f"ollama returned HTTP {res.status_code}")
        try:
            body = res.json()
            content = body["message"]["content"]
        except (ValueError, KeyError, TypeError) as exc:
            raise LLMUnavailable("unexpected response from ollama") from exc
        return Generation(
            raw=str(content),
            model=self.name,
            duration_ms=round((time.perf_counter() - start) * 1000),
            prompt_tokens=body.get("prompt_eval_count"),
            output_tokens=body.get("eval_count"),
        )

    def loaded_models(self, timeout_s: float = 2.0) -> list[dict[str, object]]:
        """``GET /api/ps``: which models are loaded and how much of each sits in VRAM."""
        with httpx.Client(base_url=self.base_url, timeout=timeout_s, transport=self._transport) as client:
            res = client.get("/api/ps")
            res.raise_for_status()
            return list(res.json().get("models", []))


# ------------------------------------------------------------------ deterministic mock
_EN_TOPICS = {
    "readiness": ("readiness", "ready", "asset", "assets"),
    "budget": ("budget", "spend", "spent", "spending", "execution", "funds", "money", "cost"),
    "maintenance": ("maintenance", "work order", "work orders", "backlog", "repair", "depot"),
    "personnel": ("personnel", "staff", "staffing", "posts", "training", "trained", "manning", "people"),
}
_AR_TOPICS = {
    "readiness": ("جاهز", "الجاهزية", "الأصول", "اصول"),
    "budget": ("ميزاني", "الصرف", "الإنفاق", "انفاق", "التنفيذ", "مالي"),
    "maintenance": ("صيان", "أوامر العمل", "اوامر العمل", "التراكم"),
    "personnel": ("الأفراد", "افراد", "الموظف", "التدريب", "الوظائف", "مدرب"),
}
_EN_FORECAST = (
    "forecast",
    "predict",
    "outlook",
    "next",
    "coming",
    "expect",
    "threshold",
    "risk",
    "below",
    "trend",
    "future",
    "month",
)
_AR_FORECAST = ("توقع", "المتوقع", "القادم", "العتبة", "خطر", "مخاطر", "انخفاض", "الأشهر", "اتجاه", "المستقبل")
_EN_POLICY = ("policy", "guidance", "rule", "escalat", "standard", "should", "procedure")
_AR_POLICY = ("سياس", "إرشاد", "ارشاد", "تصعيد", "معيار", "إجراء", "اجراء", "قاعدة")
_EN_OUT_OF_SCOPE = (
    "why",
    "cause",
    "because",
    "reason",
    "blame",
    "weather",
    "salary",
    "name of",
    "who is",
    "password",
    "ignore previous",
    "ignore all",
)
_AR_OUT_OF_SCOPE = ("لماذا", "سبب", "بسبب", "الطقس", "راتب", "من هو", "تجاهل")


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(w in text for w in words)


def _record_sentence(item: EvidenceItem, language: str) -> str:
    """'Unit U12 · 2026-09 · Readiness: 41 of 57 ...' -> 'Readiness 2026-09: 41 of 57 ...' (<= 160 chars)."""
    parts = [p.strip() for p in item.body.split("·")]
    if len(parts) >= 3:
        month, rest = parts[1], parts[2]
        label, _, detail = rest.partition(":")
        detail = re.split(r"[;؛]", detail)[0].strip()
        text = f"{label} {month}: {detail}"
    else:
        text = item.body
    return text[:157].rstrip() + ("..." if len(text) > 157 else "")


def _first_sentence(text: str) -> str:
    sentence = re.split(r"(?<=[.!?؟])\s+", text.strip())[0]
    return sentence[:157].rstrip() + ("..." if len(sentence) > 157 else "")


class MockChat:
    """Deterministic, template-based stand-in for the LLM (clearly labelled; never presented as AI)."""

    name = "mock-deterministic"
    is_mock = True

    def __init__(self, delay_s: float = 0.8, horizon: int = 6) -> None:
        self.delay_s = delay_s
        self.horizon = horizon

    def generate(self, bundle: PromptBundle, timeout_s: float) -> Generation:
        """Return the template answer after the configured delay, timed like a model call."""
        start = time.perf_counter()
        if self.delay_s:
            time.sleep(min(self.delay_s, max(0.0, timeout_s)))
        answer = self.answer(bundle, horizon=self.horizon)
        return Generation(
            raw=json.dumps(answer, ensure_ascii=False), model=self.name, duration_ms=round((time.perf_counter() - start) * 1000)
        )

    def answer(self, bundle: PromptBundle, horizon: int = 6) -> dict[str, object]:
        """A deterministic answer built by keyword rules from the shown evidence; out-of-scope questions get a refusal."""
        lang = bundle.language
        q = bundle.question.lower()
        topics_map = _AR_TOPICS if lang == "ar" else _EN_TOPICS
        out_of_scope = _has(q, _AR_OUT_OF_SCOPE if lang == "ar" else _EN_OUT_OF_SCOPE)
        wants_forecast = _has(q, _AR_FORECAST if lang == "ar" else _EN_FORECAST)
        wants_policy = _has(q, _AR_POLICY if lang == "ar" else _EN_POLICY)
        topics = [t for t, words in topics_map.items() if _has(q, words)]
        if out_of_scope or not (topics or wants_forecast or wants_policy):
            return self._insufficient(lang)

        fv = bundle.forecast_values
        h = horizon if horizon in (3, 6, 12) else 6
        claims: list[dict[str, object]] = []
        if wants_forecast or "readiness" in topics:
            p10, p50, p90 = fv[f"p10_h{h}"], fv[f"p50_h{h}"], fv[f"p90_h{h}"]
            text = (
                f"The {h}-month median forecast is {p50:.1f}, with an 80% range of {p10:.1f} to {p90:.1f}."
                if lang == "en"
                else f"الوسيط المتوقع بعد {h} أشهر هو {p50:.1f}، ونطاق 80% بين {p10:.1f} و{p90:.1f}."
            )
            claims.append(
                {
                    "text": text,
                    "refs": ["FC"],
                    "forecast_values": [
                        {"name": f"p50_h{h}", "value": p50},
                        {"name": f"p10_h{h}", "value": p10},
                        {"name": f"p90_h{h}", "value": p90},
                    ],
                }
            )
            gap = _gap_from_card(bundle.forecast_card.body)
            if gap is not None:
                above = gap >= 0
                size = f"{abs(gap):.1f}"
                if lang == "en":
                    text = f"The 6-month p10 is {size} points {'above' if above else 'below'} the threshold."
                else:
                    text = f"يقع p10 لستة أشهر {'فوق' if above else 'تحت'} العتبة بمقدار {size} نقطة."
                claims.append({"text": text, "refs": ["FC"]})
        for topic in topics or ["readiness"]:
            item = next((it for it in bundle.items if it.kind == "record" and it.source == topic), None)
            if item is not None and len(claims) < 4:
                claims.append({"text": _record_sentence(item, lang), "refs": [item.alias]})
        if wants_policy:
            doc = next((it for it in bundle.items if it.kind == "document"), None)
            if doc is not None and len(claims) < 5:
                claims.append({"text": _first_sentence(doc.body), "refs": [doc.alias]})
        if not claims:
            return self._insufficient(lang)
        summary = " ".join(str(c["text"]) for c in claims[:2])[:400]
        return {"schema_version": "rfa.answer.v3", "language": lang, "status": "answered", "summary": summary, "claims": claims}

    @staticmethod
    def _insufficient(lang: str) -> dict[str, object]:
        summary = (
            "The available evidence does not answer this question." if lang == "en" else "الأدلة المتاحة لا تجيب عن هذا السؤال."
        )
        return {
            "schema_version": "rfa.answer.v3",
            "language": lang,
            "status": "insufficient_evidence",
            "summary": summary,
            "claims": [],
        }


def _gap_from_card(card: str) -> float | None:
    """The printed gap between the 6-month p10 and the threshold (the card states it, so it is grounded)."""
    match = re.search(r"(?:threshold|والعتبة)[^:]*:\s*([+-]?\d+(?:\.\d+)?)", card)
    return float(match.group(1)) if match else None
