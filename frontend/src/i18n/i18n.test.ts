import { describe, expect, it } from "vitest";

import i18n, { setLanguage } from ".";
import ar from "./ar.json";
import en from "./en.json";

const PLURAL = /_(zero|one|two|few|many|other)$/;

function keys(obj: object, prefix = ""): Set<string> {
  const out = new Set<string>();
  for (const [k, v] of Object.entries(obj)) {
    const key = `${prefix}${k.replace(PLURAL, "")}`;
    if (typeof v === "object" && v !== null) keys(v as object, `${key}.`).forEach((x) => out.add(x));
    else out.add(key);
  }
  return out;
}

describe("translations", () => {
  it("English and Arabic define the same keys", () => {
    const missingInArabic = [...keys(en)].filter((k) => !keys(ar).has(k));
    const missingInEnglish = [...keys(ar)].filter((k) => !keys(en).has(k));
    expect(missingInArabic).toEqual([]);
    expect(missingInEnglish).toEqual([]);
  });

  it("Arabic strings are in Arabic script", () => {
    const untranslated: string[] = [];
    const walk = (a: Record<string, unknown>, e: Record<string, unknown>, path: string) => {
      for (const [k, v] of Object.entries(a)) {
        if (typeof v === "object" && v !== null)
          walk(v as Record<string, unknown>, (e[k] ?? {}) as Record<string, unknown>, `${path}${k}.`);
        else if (
          typeof v === "string" &&
          !/[؀-ۿ]/.test(v) &&
          !["app.short", "lang.switch", "ops.psi"].includes(`${path}${k}`)
        ) {
          untranslated.push(`${path}${k}`);
        }
      }
    };
    walk(ar, en, "");
    expect(untranslated).toEqual([]);
  });

  it("uses Arabic plural forms", async () => {
    await i18n.changeLanguage("ar");
    expect(i18n.t("unit.months", { count: 3 })).toBe("3 أشهر");
    expect(i18n.t("unit.months", { count: 12 })).toBe("12 شهرًا");
    expect(i18n.t("unit.months", { count: 1 })).toBe("شهر واحد");
    await i18n.changeLanguage("en");
    expect(i18n.t("unit.months", { count: 1 })).toBe("1 month");
  });

  it("switching language sets the document direction and language", async () => {
    await setLanguage("ar");
    expect(document.documentElement.dir).toBe("rtl");
    expect(document.documentElement.lang).toBe("ar");
    await setLanguage("en");
    expect(document.documentElement.dir).toBe("ltr");
  });
});
