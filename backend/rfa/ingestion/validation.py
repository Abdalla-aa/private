"""Row validation for the four source exports (FR-02).

Each row is checked against its source's rules and mapped from the source's unit alias to the canonical unit id.
A row that fails goes to quarantine with one reason code; accepted rows are typed. Duplicate (unit, month) keys
keep the first row and quarantine the rest.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

# source -> (alias column, month column)
KEYS = {
    "readiness": ("unit", "month"),
    "budget": ("cost_centre", "period"),
    "maintenance": ("depot_code", "month"),
    "personnel": ("hr_unit", "month"),
}
REQUIRED = {
    "readiness": ("ready_assets", "assigned_assets", "record_id"),
    "budget": ("planned_aed", "actual_aed", "currency", "record_id"),
    "maintenance": ("open_work_orders", "closed_work_orders", "backlog_days", "record_id"),
    "personnel": ("authorised", "assigned", "trained", "record_id"),
}


class RowError(ValueError):
    """A row failed validation; ``reason`` is one of the 11 quarantine reason codes."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class ValidationOutcome:
    """Accepted rows and quarantined rows (row number, reason, raw row) for one source file."""

    source: str
    accepted: list[dict[str, Any]] = field(default_factory=list)
    quarantined: list[tuple[int, str, dict[str, str]]] = field(default_factory=list)  # (row number, reason, raw)
    total: int = 0

    @property
    def quarantine_rate(self) -> float:
        """Share of rows quarantined; above 5% nothing is published."""
        return len(self.quarantined) / self.total if self.total else 0.0


def _int(value: str, *, minimum: int = 0) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise RowError("invalid_number") from None
    if number < minimum:
        raise RowError("negative_count" if minimum == 0 else "invalid_number")
    return number


def _money(value: str) -> float:
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError):
        raise RowError("invalid_number") from None
    if amount < 0:
        raise RowError("negative_count")
    return float(amount)


def _typed(source: str, raw: dict[str, str]) -> dict[str, Any]:
    if source == "readiness":
        ready, assigned = _int(raw["ready_assets"]), _int(raw["assigned_assets"], minimum=1)
        if ready > assigned:
            raise RowError("ready_exceeds_assigned")
        return {"ready_assets": ready, "assigned_assets": assigned}
    if source == "budget":
        if raw["currency"] != "AED":
            raise RowError("wrong_currency")
        return {"planned_aed": _money(raw["planned_aed"]), "actual_aed": _money(raw["actual_aed"])}
    if source == "maintenance":
        try:
            backlog = float(raw["backlog_days"])
        except ValueError:
            raise RowError("invalid_number") from None
        if backlog < 0:
            raise RowError("negative_count")
        return {
            "open_work_orders": _int(raw["open_work_orders"]),
            "closed_work_orders": _int(raw["closed_work_orders"]),
            "backlog_days": backlog,
        }
    if source == "personnel":
        authorised, assigned, trained = (_int(raw["authorised"], minimum=1), _int(raw["assigned"]), _int(raw["trained"]))
        if trained > assigned:
            raise RowError("trained_exceeds_assigned")
        if assigned > authorised:
            raise RowError("assigned_exceeds_authorised")
        return {"authorised": authorised, "assigned": assigned, "trained": trained}
    raise ValueError(f"unknown source {source}")


def validate_rows(source: str, rows: list[dict[str, str]], aliases: dict[str, str]) -> ValidationOutcome:
    """Validate one export. ``aliases`` maps this source's unit names to canonical unit ids."""
    outcome = ValidationOutcome(source=source, total=len(rows))
    alias_col, month_col = KEYS[source]
    seen: set[tuple[str, str]] = set()
    for number, raw in enumerate(rows, start=2):  # row 1 is the CSV header
        try:
            missing = [c for c in (alias_col, month_col, *REQUIRED[source]) if not (raw.get(c) or "").strip()]
            if missing:
                raise RowError("missing_field")
            month = raw[month_col].strip()
            if not MONTH.match(month):
                raise RowError("invalid_month")
            unit_id = aliases.get(raw[alias_col].strip())
            if unit_id is None:
                raise RowError("unknown_unit")
            typed = _typed(source, raw)
            key = (unit_id, month)
            if key in seen:
                raise RowError("duplicate_key")
            seen.add(key)
        except RowError as err:
            outcome.quarantined.append((number, err.reason, raw))
            continue
        outcome.accepted.append({"unit_id": unit_id, "month": month, "record_id": raw["record_id"], **typed})
    return outcome
