import { describe, expect, it } from "vitest";

import { ApiError } from "../api/client";
import i18n from "../i18n";
import { forecast, readiness } from "../test/fixtures";
import { buildChartRows, yDomain } from "./chartData";
import { errorMessage } from "./errors";
import { addMonths, formatMonth, formatPct } from "./format";
import { renderMarkdown } from "./markdown";
import { matchRoute } from "./router";

describe("chart data", () => {
  it("keeps the last 24 actual months and anchors the forecast at the last actual value", () => {
    const rows = buildChartRows(readiness().series, forecast(), 24);
    expect(rows).toHaveLength(24 + 6);
    const anchor = rows[23]!;
    expect(anchor.month).toBe("2026-10");
    expect(anchor.p50).toBe(anchor.actual);
    expect(anchor.band).toEqual([anchor.actual, anchor.actual]);
    expect(rows[24]).toMatchObject({ month: "2026-11", p10: 66, p50: 75, p90: 84, band: [66, 84] });
    expect(rows[24]!.actual).toBeUndefined();
  });

  it("returns only history when there is no forecast", () => {
    expect(buildChartRows(readiness().series, undefined, 12)).toHaveLength(12);
  });

  it("chooses a y-range that contains the threshold and the interval, clamped to 0-100", () => {
    const rows = buildChartRows(readiness().series, forecast(), 24);
    const [low, high] = yDomain(rows, 65);
    expect(low).toBeLessThanOrEqual(60);
    expect(high).toBeGreaterThanOrEqual(89);
    expect(yDomain([{ month: "2026-01", actual: 99, band: [97, 100] }], 99)).toEqual([90, 100]);
    expect(yDomain([], undefined)).toEqual([0, 100]);
  });
});

describe("formatting", () => {
  it("adds months across year boundaries", () => {
    expect(addMonths("2026-10", 3)).toBe("2027-01");
    expect(addMonths("2026-01", -1)).toBe("2025-12");
  });

  it("formats months and percentages with Latin digits in Arabic", () => {
    expect(formatMonth("2027-04", "en", "long")).toBe("April 2027");
    const ar = formatMonth("2027-04", "ar", "long");
    expect(ar).toContain("2027");
    expect(ar).toMatch(/[؀-ۿ]/);
    expect(formatPct(84.71, "ar")).toContain("84.7");
    expect(formatPct(84.71, "en")).toBe("84.7%");
  });
});

describe("router", () => {
  it.each([
    ["/", { name: "home" }],
    ["/signin", { name: "signin" }],
    ["/units/u12", { name: "unit", unitId: "U12" }],
    ["/assistant", { name: "assistant" }],
    ["/assistant/jobs/abc", { name: "assistant", jobId: "abc" }],
    ["/briefs/", { name: "briefs" }],
    ["/briefs/xyz", { name: "brief", briefId: "xyz" }],
    ["/operations", { name: "operations" }],
    ["/units", { name: "notfound" }],
    ["/briefs/a/b", { name: "notfound" }],
  ])("%s", (path, route) => {
    expect(matchRoute(path)).toEqual(route);
  });
});

describe("markdown", () => {
  it("turns citation markers into buttons", () => {
    const html = renderMarkdown("Median 75. [FC] and [E2]");
    expect(html).toContain('class="cite" data-alias="FC">FC</button>');
    expect(html).toContain('data-alias="E2"');
  });

  it("removes script, event handlers and javascript: links", () => {
    const html = renderMarkdown(
      'Hi <script>alert(1)</script><img src=x onerror="alert(2)"> [x](javascript:alert(3)) <a href="https://example.org" onclick="evil()">ok</a>',
    );
    expect(html).not.toMatch(/script|onerror|onclick|javascript:|<img/i);
    expect(html).toContain('href="https://example.org"');
  });
});

describe("error messages", () => {
  it("maps codes to the interface language and fills in the wait time", async () => {
    await i18n.changeLanguage("en");
    expect(errorMessage(i18n.t, new ApiError(503, "assistant_busy", "x", 12), "en")).toBe(
      "The assistant queue is full. Try again in 12 seconds.",
    );
    await i18n.changeLanguage("ar");
    expect(errorMessage(i18n.t, new ApiError(503, "assistant_busy", "x", 12), "ar")).toContain("12");
    await i18n.changeLanguage("en");
  });

  it("adds the server detail only for validation problems and only in English", () => {
    const err = new ApiError(422, "weak_password", "new password needs: at least 12 characters");
    expect(errorMessage(i18n.t, err, "en")).toBe(
      "Choose a stronger password. New password needs: at least 12 characters.",
    );
    expect(errorMessage(i18n.t, new ApiError(418, "teapot", "short and stout"), "en")).toBe(
      "Something went wrong (teapot).",
    );
    expect(errorMessage(i18n.t, new Error("boom"), "en")).toBe("Something went wrong (client).");
  });
});
