"""Evidence cards: one short bilingual text per unit, month and source, plus the per-request forecast card.

Cards print the derived numbers a brief needs (month-on-month change, budget execution, gap to the threshold),
so the model never has to calculate them and numeric grounding (check 8) can verify every number it writes.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

SOURCE_CODES = {"readiness": "RDY", "budget": "BDG", "maintenance": "MNT", "personnel": "PER"}
SOURCE_LABELS = {
    "readiness": ("Readiness", "الجاهزية"),
    "budget": ("Budget", "الميزانية"),
    "maintenance": ("Maintenance", "الصيانة"),
    "personnel": ("Personnel", "الأفراد"),
}


def evidence_base_id(source: str, unit_id: str, month: str) -> str:
    """The unversioned evidence id of a card, for example ``EV-RDY-U01-2026-10``."""
    return f"EV-{SOURCE_CODES[source]}-{unit_id}-{month}"


def _signed(value: float) -> str:
    return f"{value:+.1f}".replace("+-", "-")


def _millions(aed: float) -> str:
    return f"{aed / 1_000_000:.2f}"


@dataclass(frozen=True)
class Card:
    """One bilingual evidence card: a unit's figures from one source for one month, as the model sees them."""

    source: str
    unit_id: str
    month: str
    body_en: str
    body_ar: str

    @property
    def base_id(self) -> str:
        """The card's unversioned evidence id."""
        return evidence_base_id(self.source, self.unit_id, self.month)

    @property
    def content_sha256(self) -> str:
        """Hash of both language bodies; a changed hash gives the card a new version."""
        return hashlib.sha256((self.body_en + "\n" + self.body_ar).encode("utf-8")).hexdigest()


def render_cards(unit_id: str, source: str, rows: list[dict[str, Any]]) -> list[Card]:
    """Render one card per month for one unit and source. ``rows`` are validated rows sorted by month."""
    cards: list[Card] = []
    prev: dict[str, Any] | None = None
    for row in rows:
        month = row["month"]
        if source == "readiness":
            pct = 100.0 * row["ready_assets"] / row["assigned_assets"]
            en = (
                f"Unit {unit_id} · {month} · Readiness: {row['ready_assets']} of {row['assigned_assets']} assets "
                f"ready ({pct:.1f}%)"
            )
            ar = (
                f"الوحدة {unit_id} · {month} · الجاهزية: {row['ready_assets']} من {row['assigned_assets']} "
                f"أصلاً جاهزة ({pct:.1f}%)"
            )
            if prev is not None:
                prev_pct = 100.0 * prev["ready_assets"] / prev["assigned_assets"]
                delta = round(pct, 1) - round(prev_pct, 1)
                en += f"; change since {prev['month']}: {_signed(delta)} points"
                ar += f"؛ التغير منذ {prev['month']}: {_signed(delta)} نقطة"
        elif source == "budget":
            execution = 100.0 * row["actual_aed"] / row["planned_aed"] if row["planned_aed"] else 0.0
            en = (
                f"Unit {unit_id} · {month} · Budget: AED {_millions(row['actual_aed'])} million spent of "
                f"AED {_millions(row['planned_aed'])} million planned ({execution:.1f}% executed)"
            )
            ar = (
                f"الوحدة {unit_id} · {month} · الميزانية: صُرف {_millions(row['actual_aed'])} مليون درهم من "
                f"{_millions(row['planned_aed'])} مليون درهم مخطط ({execution:.1f}% نسبة التنفيذ)"
            )
        elif source == "maintenance":
            en = (
                f"Unit {unit_id} · {month} · Maintenance: {row['open_work_orders']} open work orders, "
                f"{row['closed_work_orders']} closed; backlog {row['backlog_days']:.1f} days"
            )
            ar = (
                f"الوحدة {unit_id} · {month} · الصيانة: {row['open_work_orders']} أوامر عمل مفتوحة، "
                f"{row['closed_work_orders']} مغلقة؛ التراكم {row['backlog_days']:.1f} يومًا"
            )
            if prev is not None:
                change = row["open_work_orders"] - prev["open_work_orders"]
                en += f"; open orders change since {prev['month']}: {change:+d}"
                ar += f"؛ تغير الأوامر المفتوحة منذ {prev['month']}: {change:+d}"
        elif source == "personnel":
            filled = 100.0 * row["assigned"] / row["authorised"]
            en = (
                f"Unit {unit_id} · {month} · Personnel: {row['assigned']} of {row['authorised']} authorised posts "
                f"filled ({filled:.1f}%); {row['trained']} fully trained"
            )
            ar = (
                f"الوحدة {unit_id} · {month} · الأفراد: {row['assigned']} من {row['authorised']} وظيفة معتمدة "
                f"مشغولة ({filled:.1f}%)؛ {row['trained']} مدربون بالكامل"
            )
        else:
            raise ValueError(f"unknown source {source}")
        cards.append(Card(source=source, unit_id=unit_id, month=month, body_en=en, body_ar=ar))
        prev = row
    return cards


# ------------------------------------------------------------------ forecast card (per request, never embedded)
FC_NAMES = [f"{q}_h{h}" for h in (3, 6, 12) for q in ("p10", "p50", "p90")]


def forecast_values(quantiles: dict[str, list[float]]) -> dict[str, float]:
    """The nine named numbers the model may copy into ``forecast_values`` (check 7)."""
    out: dict[str, float] = {}
    for h in (3, 6, 12):
        for q in ("p10", "p50", "p90"):
            out[f"{q}_h{h}"] = round(float(quantiles[q][h - 1]), 1)
    return out


def forecast_card_id(unit_id: str, as_of: str, forecast_run_id: str) -> str:
    """The evidence id of a forecast card, tied to the forecast run that produced it."""
    digest = hashlib.sha256(forecast_run_id.encode()).hexdigest()[:8]
    return f"FC-{unit_id}-{as_of}@{digest}"


def render_forecast_card(
    *,
    unit_id: str,
    as_of: str,
    policy: str,
    model_spec: str,
    values: dict[str, float],
    last_actual: float,
    threshold: float,
    fallback: bool,
    language: str,
) -> str:
    """The forecast card text in one language, with the gap to the threshold and the change already computed."""
    gap = round(values["p10_h6"] - threshold, 1)
    change = round(values["p50_h6"] - round(last_actual, 1), 1)
    method = "seasonal-naive fallback" if fallback else f"{policy}, {model_spec}"
    if language == "ar":
        return (
            f"توقع الوحدة {unit_id} من {as_of} بفترة تنبؤ 80% ({method}): "
            f"بعد 3 أشهر p10 {values['p10_h3']:.1f} / p50 {values['p50_h3']:.1f} / p90 {values['p90_h3']:.1f}؛ "
            f"بعد 6 أشهر p10 {values['p10_h6']:.1f} / p50 {values['p50_h6']:.1f} / p90 {values['p90_h6']:.1f}؛ "
            f"بعد 12 شهرًا p10 {values['p10_h12']:.1f} / p50 {values['p50_h12']:.1f} / p90 {values['p90_h12']:.1f}. "
            f"آخر قيمة فعلية {last_actual:.1f}؛ العتبة {threshold:.1f}؛ "
            f"الفرق بين p10 لستة أشهر والعتبة: {_signed(gap)} نقطة؛ "
            f"التغير من آخر قيمة فعلية إلى p50 لستة أشهر: {_signed(change)} نقطة."
        )
    return (
        f"Forecast for unit {unit_id} from {as_of} with an 80% prediction interval ({method}): "
        f"3 months p10 {values['p10_h3']:.1f} / p50 {values['p50_h3']:.1f} / p90 {values['p90_h3']:.1f}; "
        f"6 months p10 {values['p10_h6']:.1f} / p50 {values['p50_h6']:.1f} / p90 {values['p90_h6']:.1f}; "
        f"12 months p10 {values['p10_h12']:.1f} / p50 {values['p50_h12']:.1f} / p90 {values['p90_h12']:.1f}. "
        f"Last actual {last_actual:.1f}; threshold {threshold:.1f}; "
        f"gap between the 6-month p10 and the threshold: {_signed(gap)} points; "
        f"change from the last actual to the 6-month p50: {_signed(change)} points."
    )
