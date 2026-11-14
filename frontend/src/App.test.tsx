import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "./api/client";
import { App, safeNext } from "./App";
import { setLanguage } from "./i18n";
import { admin, analyst, context, forecast, leader, readiness } from "./test/fixtures";
import { problem, renderWithClient, stubFetch } from "./test/utils";

const unitRoutes = {
  "GET /units": {
    body: [
      { unit_id: "U01", name: "Unit 01" },
      { unit_id: "U02", name: "Unit 02" },
    ],
  },
  "GET /units/U01/readiness": { body: readiness() },
  "GET /units/U01/forecast": { body: forecast() },
  "GET /units/U01/context": { body: context },
};

beforeEach(async () => {
  await setLanguage("en");
  window.history.pushState({}, "", "/");
});

afterEach(() => {
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

describe("session gate", () => {
  it("shows sign-in when there is no session and explains a wrong password", async () => {
    stubFetch({
      "GET /auth/me": problem(401, "unauthenticated", "sign in"),
      "POST /auth/login": problem(401, "invalid_credentials", "username or password is wrong"),
    });
    renderWithClient(<App />);
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    await waitFor(() => expect(window.location.pathname).toBe("/signin"));
    await userEvent.type(screen.getByLabelText("Username"), "analyst.a");
    await userEvent.type(screen.getByLabelText("Password"), "wrong-password");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "That username and password do not match an active account.",
    );
  });

  it("signs in, recovers the CSRF token and opens the first assigned unit", async () => {
    let signedIn = false;
    const stub = stubFetch({
      "GET /auth/me": () => (signedIn ? { body: analyst } : problem(401, "unauthenticated", "sign in")),
      "POST /auth/login": () => {
        signedIn = true;
        return { body: { ok: true, csrf_token: "csrf-123", must_change_password: false } };
      },
      ...unitRoutes,
    });
    renderWithClient(<App />);
    await userEvent.type(await screen.findByLabelText("Username"), "analyst.a");
    await userEvent.type(screen.getByLabelText("Password"), "Correct-Horse-Battery-9");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Unit 01" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/units/U01");
    expect(stub.calls.find((c) => c.path === "/auth/login")!.body).toEqual({
      username: "analyst.a",
      password: "Correct-Horse-Battery-9",
    });
    expect(screen.getByRole("note")).toHaveTextContent("Mock model in use");
  });

  it("returns to the requested page after signing in, and only to internal pages", async () => {
    let signedIn = false;
    stubFetch({
      "GET /auth/me": () => (signedIn ? { body: analyst } : problem(401, "unauthenticated", "sign in")),
      "POST /auth/login": () => {
        signedIn = true;
        return { body: { ok: true, csrf_token: "csrf-123", must_change_password: false } };
      },
      "GET /units": {
        body: [
          { unit_id: "U01", name: "Unit 01" },
          { unit_id: "U02", name: "Unit 02" },
        ],
      },
      "GET /units/U02/readiness": { body: readiness("U02") },
      "GET /units/U02/forecast": { body: forecast({ unit_id: "U02" }) },
      "GET /units/U02/context": { body: { ...context, unit_id: "U02" } },
    });
    window.history.pushState({}, "", "/units/U02");
    renderWithClient(<App />);
    await waitFor(() => expect(window.location.search).toBe("?next=%2Funits%2FU02"));
    await userEvent.type(await screen.findByLabelText("Username"), "analyst.a");
    await userEvent.type(screen.getByLabelText("Password"), "Correct-Horse-Battery-9");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Unit 02" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/units/U02");
  });

  it("ignores a next parameter that points elsewhere", () => {
    expect(safeNext("//evil.example/x", analyst)).toBeNull();
    expect(safeNext("/\\evil.example", analyst)).toBeNull();
    expect(safeNext("https://evil.example", analyst)).toBeNull();
    expect(safeNext("/operations", analyst)).toBeNull();
    expect(safeNext("/units/U02", analyst)).toBe("/units/U02");
    expect(safeNext("/assistant?unit=U01", analyst)).toBe("/assistant?unit=U01");
  });

  it("forces a password change before anything else, with client-side checks", async () => {
    let changed = false;
    const stub = stubFetch({
      "GET /auth/me": () => ({ body: { ...analyst, must_change_password: !changed } }),
      "POST /auth/password": () => {
        changed = true;
        return { status: 204 };
      },
      ...unitRoutes,
    });
    renderWithClient(<App />);
    expect(await screen.findByRole("heading", { name: "Choose a new password" })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Current password"), "Admin-Set-Password-1");
    await userEvent.type(screen.getByLabelText("New password"), "short");
    await userEvent.click(screen.getByRole("button", { name: "Save password" }));
    expect(screen.getByRole("alert")).toHaveTextContent("at least 12 characters");
    await userEvent.clear(screen.getByLabelText("New password"));
    await userEvent.type(screen.getByLabelText("New password"), "my-analyst.a-password");
    await userEvent.click(screen.getByRole("button", { name: "Save password" }));
    expect(screen.getByRole("alert")).toHaveTextContent("cannot contain your username");
    await userEvent.clear(screen.getByLabelText("New password"));
    await userEvent.type(screen.getByLabelText("New password"), "Tangerine-Sky-4417");
    await userEvent.type(screen.getByLabelText("Repeat the new password"), "Tangerine-Sky-4418");
    await userEvent.click(screen.getByRole("button", { name: "Save password" }));
    expect(screen.getByRole("alert")).toHaveTextContent("different");
    await userEvent.clear(screen.getByLabelText("Repeat the new password"));
    await userEvent.type(screen.getByLabelText("Repeat the new password"), "Tangerine-Sky-4417");
    await userEvent.click(screen.getByRole("button", { name: "Save password" }));
    expect(await screen.findByRole("heading", { name: "Unit 01" })).toBeInTheDocument();
    expect(stub.calls.find((c) => c.path === "/auth/password")!.headers["X-CSRF-Token"]).toBe("csrf-123");
  });

  it("returns to sign-in with a notice when the session ends", async () => {
    let alive = true;
    stubFetch({
      "GET /auth/me": () => (alive ? { body: analyst } : problem(401, "unauthenticated", "sign in")),
      "GET /units": { body: [{ unit_id: "U01", name: "Unit 01" }] },
      "GET /units/U01/readiness": () => {
        alive = false;
        return problem(401, "unauthenticated", "session expired");
      },
    });
    window.history.pushState({}, "", "/units/U01");
    renderWithClient(<App />);
    expect(await screen.findByText("Your session ended. Sign in again to continue.")).toBeInTheDocument();
  });
});

describe("roles", () => {
  it("sends an administrator to the data quality page", async () => {
    stubFetch({
      "GET /auth/me": { body: admin },
      "GET /admin/quality": {
        body: {
          snapshot_version: "synth-v1",
          as_of: "2026-10",
          published_at: "2026-11-14T17:00:00Z",
          sources: { readiness: { completeness: 1, freshness_days: 13, quarantined_rows: 2, total_rows: 3038 } },
          distribution: {
            readiness_pct: {
              reference_window: "a",
              current_window: "b",
              reference_mean: 81.66,
              current_mean: 81.51,
              psi: 0.036,
            },
          },
          runs: [
            {
              source: "readiness",
              file_name: "readiness.csv",
              rows_total: 3038,
              rows_accepted: 3036,
              rows_quarantined: 2,
              status: "ok",
            },
          ],
          quarantine_reasons: [{ source: "readiness", reason_code: "unknown_unit", n: 1 }],
          availability_7d: { probes: 0, ok: 0, pct: null, p95_ms: null },
        },
      },
    });
    renderWithClient(<App />);
    expect(await screen.findByRole("heading", { name: "Data quality", level: 1 })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/operations");
    expect(screen.getByText("unknown_unit")).toBeInTheDocument();
    expect(screen.getByText(/rfa admin triage/)).toBeInTheDocument();
    expect(screen.queryByRole("note")).not.toBeInTheDocument(); // the mock banner is for assistant users
  });

  it("keeps a leader away from the assistant", async () => {
    stubFetch({ "GET /auth/me": { body: leader }, ...unitRoutes });
    window.history.pushState({}, "", "/assistant");
    renderWithClient(<App />);
    expect(await screen.findByRole("heading", { name: "Unit 01" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/units/U01");
    expect(screen.queryByRole("link", { name: "Ask the assistant" })).not.toBeInTheDocument();
  });

  it("hides the assistant when it is switched off", async () => {
    stubFetch({ "GET /auth/me": { body: { ...analyst, assistant_enabled: false } }, ...unitRoutes });
    window.history.pushState({}, "", "/assistant");
    renderWithClient(<App />);
    expect(await screen.findByRole("heading", { name: "Unit 01" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Ask the assistant" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Ask about this unit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });

  it("redirects an unassigned unit to the start page", async () => {
    stubFetch({ "GET /auth/me": { body: analyst }, ...unitRoutes });
    window.history.pushState({}, "", "/units/U77");
    renderWithClient(<App />);
    expect(await screen.findByRole("heading", { name: "Unit 01" })).toBeInTheDocument();
  });
});
