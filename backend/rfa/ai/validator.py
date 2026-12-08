"""Answer schema ``rfa.answer.v3`` and the eight deterministic output checks (D.2.5).

The full model response is buffered and checked in order; the first failing check decides:

1. parses as JSON                              -> invalid_json            -> job failed/invalid_output
2. matches rfa.answer.v3                       -> schema_violation        -> job failed/invalid_output
3. declared language = requested language      -> language_mismatch       -> job failed/invalid_output
4. summary script share of all letters        -> language_mismatch       -> job failed/invalid_output
   (Arabic >= 60% for ar, Latin >= 90% for en)
5. every alias was shown in this prompt        -> unknown_citation        -> job failed/invalid_output
6. every cited record belongs to the job unit  -> unauthorised_citation   -> job failed/invalid_output (+ alert)
7. forecast_values equal the forecast (+-0.05)  -> forecast_value_mismatch -> job failed/invalid_output
8. every number is grounded in the evidence    -> ungrounded_number       -> result "insufficient_evidence"

The checks prove structure, provenance and that every number appears in the evidence; they do not prove that a
sentence is supported in meaning. That is what human review (four-eyes approval) is for.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

SCHEMA_VERSION = "rfa.answer.v3"
Alias = Literal["FC", "E1", "E2", "E3", "E4", "E5"]
FcName = Literal["p10_h3", "p50_h3", "p90_h3", "p10_h6", "p50_h6", "p90_h6", "p10_h12", "p50_h12", "p90_h12"]
FailureCode = Literal[
    "invalid_json",
    "schema_violation",
    "language_mismatch",
    "unknown_citation",
    "unauthorised_citation",
    "forecast_value_mismatch",
    "ungrounded_number",
]
CHECK_ORDER: list[str] = [
    "invalid_json",
    "schema_violation",
    "language_mismatch",
    "language_mismatch",
    "unknown_citation",
    "unauthorised_citation",
    "forecast_value_mismatch",
    "ungrounded_number",
]


class ForecastValue(BaseModel):
    """A forecast value quoted by an answer; it must equal the forecast exactly."""

    model_config = ConfigDict(extra="forbid")
    name: FcName
    value: float


class Claim(BaseModel):
    """One statement of an answer with the aliases of the evidence that supports it."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=160)
    refs: list[Alias] = Field(min_length=1, max_length=3)
    forecast_values: list[ForecastValue] = Field(default_factory=list, max_length=3)


class AssistantOutput(BaseModel):
    """The answer schema rfa.answer.v3 the model must return."""

    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["rfa.answer.v3"]
    language: Literal["en", "ar"]
    status: Literal["answered", "insufficient_evidence", "clarification_needed"]
    summary: str = Field(max_length=400)
    claims: list[Claim] = Field(default_factory=list, max_length=5)

    @field_validator("claims")
    @classmethod
    def answered_needs_claims(cls, value: list[Claim], info: Any) -> list[Claim]:
        """An answer with status 'answered' must make at least one claim."""
        if info.data.get("status") == "answered" and not value:
            raise ValueError("answered output must contain at least one claim")
        return value


def answer_schema() -> dict[str, Any]:
    """JSON Schema sent to Ollama as ``format`` (``title`` keys removed: decoders ignore them)."""

    def strip(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: strip(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [strip(v) for v in node]
        return node

    schema: dict[str, Any] = strip(AssistantOutput.model_json_schema())
    return schema


@dataclass(frozen=True)
class ShownEvidence:
    """Evidence exactly as shown in this prompt, used to check citations and numbers."""

    alias: str  # "FC" or "E1".."E5"
    evidence_id: str  # full versioned id
    unit_id: str | None  # None = public document
    body: str  # exact text shown to the model


@dataclass
class ValidationResult:
    """The verdict of the eight checks: the first failing check, how many passed, and the parsed output."""

    ok: bool
    code: str
    passed: int  # number of checks passed before the first failure (8 = all)
    output: AssistantOutput | None = None
    cited_ids: list[str] = field(default_factory=list)

    @property
    def outcome(self) -> Literal["accepted", "insufficient_evidence", "rejected"]:
        """accepted, insufficient_evidence (an ungrounded number) or rejected (any other failure)."""
        if self.ok:
            return "accepted"
        return "insufficient_evidence" if self.code == "ungrounded_number" else "rejected"


ARABIC = re.compile(r"[؀-ۿ]")
LATIN = re.compile(r"[A-Za-z]")
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")
IGNORED = re.compile(r"\b(?:U\d{2}|E[1-5]|FC|h\d{1,2}|p(?:10|50|90)|(?:19|20)\d{2}-\d{2}(?:-\d{2})?)\b")
YEARS = re.compile(r"\b((?:19|20)\d{2})-\d{2}\b")


def script_ok(text: str, language: str) -> bool:
    """Check 4: the requested language's script makes up most of the letters (Arabic >= 60 %, Latin >= 90 %).

    Every letter counts, whatever its script. Until 2026-12-08 only Arabic and Latin letters were counted, so an
    Arabic answer that switched to Chinese ("لا يوجد足夠的证据来回答这个问题。", real-model run 3) passed as
    100 % Arabic.
    """
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return True
    own = len(ARABIC.findall(text)) if language == "ar" else len(LATIN.findall(text))
    return own / len(letters) >= (0.6 if language == "ar" else 0.9)


def _normalise(text: str) -> str:
    t = text.translate(_DIGITS).replace("٫", ".").replace("٬", "").replace("٪", "%")
    return re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)


def numbers(text: str) -> list[tuple[float, int]]:
    """Numbers written in a text with their decimal places; unit codes, aliases, horizons and dates removed."""
    cleaned = IGNORED.sub(" ", _normalise(text))
    return [(float(n), len(n.split(".")[1]) if "." in n else 0) for n in NUMBER.findall(cleaned)]


def grounded_set(evidence: list[ShownEvidence], forecast: dict[str, float]) -> set[float]:
    """Every number the answer may use: numbers and years in the shown evidence, and the forecast values."""
    grounded: set[float] = set()
    for item in evidence:
        grounded.update(v for v, _ in numbers(item.body))
        grounded.update(float(y) for y in YEARS.findall(_normalise(item.body)))
    grounded.update(float(v) for v in forecast.values())
    return grounded | {abs(x) for x in grounded}


def is_grounded(value: float, decimals: int, grounded: set[float]) -> bool:
    """A number matches when it equals a shown number rounded to the precision the text uses."""
    tolerance = 0.5 if decimals == 0 else 0.05
    return any(abs(value - g) <= tolerance + 1e-9 for g in grounded)


def validate(
    raw: str, *, language: str, unit_id: str, evidence: list[ShownEvidence], forecast: dict[str, float]
) -> ValidationResult:
    """Run the eight checks in order on one buffered model response."""
    try:
        obj = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return ValidationResult(False, "invalid_json", 0)
    try:
        out = AssistantOutput.model_validate(obj)
    except ValidationError:
        return ValidationResult(False, "schema_violation", 1)
    if out.language != language:
        return ValidationResult(False, "language_mismatch", 2)
    if not script_ok(out.summary, language):
        return ValidationResult(False, "language_mismatch", 3)
    shown = {e.alias: e for e in evidence}
    cited: list[str] = []
    for claim in out.claims:
        for alias in claim.refs:
            if alias not in shown:
                return ValidationResult(False, "unknown_citation", 4)
    for claim in out.claims:
        for alias in claim.refs:
            item = shown[alias]
            if item.unit_id not in (None, unit_id):
                return ValidationResult(False, "unauthorised_citation", 5)
            if item.evidence_id not in cited:
                cited.append(item.evidence_id)
    for claim in out.claims:
        for fv in claim.forecast_values:
            if fv.name not in forecast or abs(forecast[fv.name] - fv.value) > 0.05:
                return ValidationResult(False, "forecast_value_mismatch", 6)
    grounded = grounded_set(evidence, forecast)
    for text in [out.summary, *(c.text for c in out.claims)]:
        for value, decimals in numbers(text):
            if not is_grounded(value, decimals, grounded):
                return ValidationResult(False, "ungrounded_number", 7, out, cited)
    return ValidationResult(True, "ok", 8, out, cited)
