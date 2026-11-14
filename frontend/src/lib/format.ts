// Locale-aware formatting. Arabic uses Latin digits (nu-latn): the evidence, the validator and the data all use
// Western digits, and the UAE commonly does too, so numbers read the same in both languages.

import type { Language } from "../api/types";

export function localeFor(lang: Language): string {
  return lang === "ar" ? "ar-AE-u-nu-latn" : "en-GB";
}

function monthDate(ym: string): Date {
  const [year, month] = ym.split("-").map(Number);
  return new Date(Date.UTC(year ?? 1970, (month ?? 1) - 1, 1));
}

export function formatMonth(ym: string, lang: Language, style: "short" | "long" = "short"): string {
  return new Intl.DateTimeFormat(localeFor(lang), { month: style, year: "numeric", timeZone: "UTC" }).format(
    monthDate(ym),
  );
}

/** Compact axis label: "Oct 26" / "أكتوبر 26". */
export function formatMonthTick(ym: string, lang: Language): string {
  return new Intl.DateTimeFormat(localeFor(lang), { month: "short", year: "2-digit", timeZone: "UTC" }).format(
    monthDate(ym),
  );
}

export function formatPct(value: number, lang: Language, digits = 1): string {
  return new Intl.NumberFormat(localeFor(lang), {
    style: "percent",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value / 100);
}

export function formatNumber(value: number, lang: Language, digits = 0): string {
  return new Intl.NumberFormat(localeFor(lang), {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

export function formatDateTime(iso: string, lang: Language): string {
  return new Intl.DateTimeFormat(localeFor(lang), { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
}

export function formatTime(date: Date, lang: Language): string {
  return new Intl.DateTimeFormat(localeFor(lang), { hour: "2-digit", minute: "2-digit" }).format(date);
}

export function addMonths(ym: string, k: number): string {
  const [year, month] = ym.split("-").map(Number);
  const total = (year ?? 1970) * 12 + (month ?? 1) - 1 + k;
  return `${String(Math.floor(total / 12)).padStart(4, "0")}-${String((total % 12) + 1).padStart(2, "0")}`;
}

export function newIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return `k-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}
