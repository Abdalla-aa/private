import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ForecastOut } from "../api/types";
import { setLanguage } from "../i18n";
import { analyst, context, forecast, readiness } from "../test/fixtures";
import { renderWithClient, stubFetch } from "../test/utils";
import { UnitPage } from "./UnitPage";

function setup(fc: Partial<ForecastOut> = {}) {
  return stubFetch({
    "GET /units": { body: [{ unit_id: "U01", name: "Unit 01" }] },
    "GET /units/U01/readiness": { body: readiness() },
    "GET /units/U01/forecast": ({ url }) => {
      const horizon = Number(new URL(url, "http://x").searchParams.get("horizon"));
      return { body: forecast({ horizon: horizon as 3 | 6 | 12, ...fc }) };
    },
    "GET /units/U01/context": { body: context },
  });
}

beforeEach(async () => {
  await setLanguage("en");
});
afterEach(() => vi.unstubAllGlobals());

describe("unit page", () => {
  it("states that there is no flag when the interval stays above the threshold", async () => {
    setup();
    renderWithClient(<UnitPage me={analyst} unitId="U01" />);
    expect(
      await screen.findByText("No flag: the 80% interval stays above the 65% threshold through April 2027."),
    ).toBeInTheDocument();
    expect(screen.getByText(/133 of 157|of 157 assets ready/)).toBeInTheDocument();
  });

  it("flags a lower bound below the threshold (FR-05)", async () => {
    setup({ flags: ["lower_bound_below_threshold"] });
    renderWithClient(<UnitPage me={analyst} unitId="U01" />);
    expect(
      await screen.findByText("The lower bound of the 80% interval falls below the 65% threshold by April 2027."),
    ).toBeInTheDocument();
  });

  it("prefers the stronger flag when the whole interval is below", async () => {
    setup({ flags: ["lower_bound_below_threshold", "interval_below_threshold", "large_movement"] });
    renderWithClient(<UnitPage me={analyst} unitId="U01" />);
    const flags = await screen.findByTestId("flags");
    expect(flags).toHaveTextContent("The whole 80% interval is below the 65% threshold by April 2027.");
    expect(flags).not.toHaveTextContent("The lower bound");
    expect(flags).toHaveTextContent("moves sharply");
  });

  it("labels a fallback forecast", async () => {
    setup({ fallback: true, model_spec: "SNAIVE(12) fallback", cache: "miss" });
    renderWithClient(<UnitPage me={analyst} unitId="U01" />);
    expect(await screen.findByText(/seasonal-naive fallback/)).toBeInTheDocument();
  });

  it("requests the chosen horizon and shows the forecast as a table with provenance", async () => {
    const stub = setup();
    renderWithClient(<UnitPage me={analyst} unitId="U01" />);
    await screen.findByTestId("flags");
    await userEvent.click(screen.getByRole("button", { name: "12 months" }));
    await screen.findByText(/through October 2027/);
    expect(stub.calls.some((c) => c.path === "/units/U01/forecast?horizon=12")).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Show the forecast as a table" }));
    const table = screen.getByRole("table", { name: "Monthly forecast with the 80% interval" });
    expect(within(table).getAllByRole("row")).toHaveLength(1 + 12);
    expect(screen.getByText("ETS(A,N,N)")).toBeInTheDocument();
    expect(screen.getByText("FC-U01-2026-10@abcdef12")).toBeInTheDocument();
  });

  it("renders in Arabic, right to left", async () => {
    setup({ flags: ["lower_bound_below_threshold"] });
    await setLanguage("ar");
    renderWithClient(<UnitPage me={analyst} unitId="U01" />);
    expect(await screen.findByText(/ينخفض الحد الأدنى لفترة التنبؤ/)).toBeInTheDocument();
    expect(document.documentElement.dir).toBe("rtl");
    expect(screen.getByRole("button", { name: "12 شهرًا" })).toBeInTheDocument();
    await setLanguage("en");
  });
});
