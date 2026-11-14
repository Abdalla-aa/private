// Maps API failures to messages in the interface language. The server's English `detail` is shown only in
// English and only for codes whose detail adds something the code cannot say (validation and password rules).

import type { TFunction } from "i18next";

import { isApiError } from "../api/client";
import type { Language } from "../api/types";

const DETAIL_CODES = new Set(["validation_error", "weak_password"]);

export function errorMessage(t: TFunction, error: unknown, lang: Language): string {
  if (!isApiError(error)) return t("errors.unknown", { code: "client" });
  const seconds = error.retryAfterS ?? 30;
  const key = `errors.${error.code}`;
  const base = t(key, { seconds, defaultValue: "" });
  const message = base || t("errors.unknown", { code: error.code });
  if (lang === "en" && DETAIL_CODES.has(error.code) && error.detail) return `${message} ${capitalise(error.detail)}.`;
  return message;
}

function capitalise(text: string): string {
  const trimmed = text.replace(/\.$/, "");
  return trimmed.charAt(0).toUpperCase() + trimmed.slice(1);
}
