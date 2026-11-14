// English and Arabic resources, the language switch and document direction (NFR-08: full RTL rendering).

import i18n from "i18next";
import { initReactI18next } from "react-i18next";

import type { Language } from "../api/types";
import ar from "./ar.json";
import en from "./en.json";

const STORAGE_KEY = "rfa.lang";

function storedLanguage(): Language {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY);
    if (value === "ar" || value === "en") return value;
  } catch {
    // storage can be unavailable (private mode, blocked site data); fall back to the browser language
  }
  return typeof navigator !== "undefined" && navigator.language.toLowerCase().startsWith("ar") ? "ar" : "en";
}

export function applyDocumentLanguage(lang: Language): void {
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
}

export async function setLanguage(lang: Language): Promise<void> {
  try {
    window.localStorage.setItem(STORAGE_KEY, lang);
  } catch {
    // remembered for this page only
  }
  await i18n.changeLanguage(lang);
}

export function currentLanguage(): Language {
  return i18n.language === "ar" ? "ar" : "en";
}

void i18n.use(initReactI18next).init({
  resources: { en: { translation: en }, ar: { translation: ar } },
  lng: storedLanguage(),
  fallbackLng: "en",
  supportedLngs: ["en", "ar"],
  interpolation: { escapeValue: false }, // React escapes output
  returnNull: false,
  initAsync: false,
});

i18n.on("languageChanged", (lng) => applyDocumentLanguage(lng === "ar" ? "ar" : "en"));
applyDocumentLanguage(currentLanguage());

export default i18n;
