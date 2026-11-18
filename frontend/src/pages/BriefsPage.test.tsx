import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "../api/client";
import type { BriefSummary } from "../api/types";
import { setLanguage } from "../i18n";
import { analyst, brief, leader } from "../test/fixtures";
import { problem, renderWithClient, stubFetch } from "../test/utils";
import { BriefsPage } from "./BriefsPage";

function summary(overrides: Partial<BriefSummary> = {}): BriefSummary {
  return {
    brief_id: "33333333-3333-3333-3333-333333333333",
    unit_id: "U01",
    title: "U01 readiness outlook",
    status: "draft",
    ai_sourced: true,
    current_revision_no: 2,
    last_approved_revision_no: 1,
    updated_at: "2026-11-14T09:30:00Z",
    ...overrides,
  };
}

beforeEach(async () => {
  await setLanguage("en");
  setCsrfToken("csrf-123");
  window.history.replaceState(null, "", "/briefs");
});
afterEach(() => vi.unstubAllGlobals());

describe("briefs list", () => {
  it("shows an analyst every brief with its status, origin and current revision", async () => {
    stubFetch({
      "GET /units": { body: [{ unit_id: "U01", name: "Unit 01" }] },
      "GET /briefs": {
        body: {
          items: [
            summary(),
            summary({
              brief_id: "4",
              title: "U02 template brief",
              unit_id: "U02",
              status: "approved",
              ai_sourced: false,
            }),
          ],
        },
      },
    });
    renderWithClient(<BriefsPage me={analyst} />);
    const rows = within(await screen.findByTestId("brief-list")).getAllByRole("row");
    expect(rows).toHaveLength(3); // header + two briefs
    expect(rows[1]).toHaveTextContent("U01 readiness outlook");
    expect(rows[1]).toHaveTextContent("Draft");
    expect(rows[1]).toHaveTextContent("Assistant answer");
    expect(within(rows[1]!).getAllByRole("cell")[4]).toHaveTextContent(/^2$/);
    expect(rows[2]).toHaveTextContent("Approved");
    expect(rows[2]).toHaveTextContent("Template");
    expect(screen.getByRole("link", { name: "U01 readiness outlook" })).toHaveAttribute(
      "href",
      "/briefs/33333333-3333-3333-3333-333333333333",
    );
  });

  it("filters by status through the API", async () => {
    const stub = stubFetch({
      "GET /units": { body: [] },
      "GET /briefs": { body: { items: [summary()] } },
      "GET /briefs?status=approved": { body: { items: [] } },
    });
    renderWithClient(<BriefsPage me={analyst} />);
    await screen.findByTestId("brief-list");
    await userEvent.click(screen.getByRole("button", { name: "Approved" }));
    expect(await screen.findByText("No briefs match this filter.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approved" })).toHaveAttribute("aria-pressed", "true");
    expect(stub.calls.map((c) => c.path)).toContain("/briefs?status=approved");
  });

  it("creates a template brief and opens it", async () => {
    const created = brief({ brief_id: "55555555-5555-5555-5555-555555555555" });
    const stub = stubFetch({
      "GET /units": {
        body: [
          { unit_id: "U01", name: "Unit 01" },
          { unit_id: "U02", name: "Unit 02" },
        ],
      },
      "GET /briefs": { body: { items: [] } },
      "POST /briefs": { status: 201, body: created },
    });
    renderWithClient(<BriefsPage me={analyst} />);
    await userEvent.click(await screen.findByRole("button", { name: "New brief from the template" }));
    const create = screen.getByRole("button", { name: "Create draft" });
    expect(create).toBeDisabled(); // a title needs at least three characters
    await userEvent.selectOptions(screen.getByLabelText("Unit"), "U02");
    await userEvent.type(screen.getByLabelText("Title"), "  Q1 outlook  ");
    await userEvent.click(create);
    await waitFor(() => expect(window.location.pathname).toBe("/briefs/55555555-5555-5555-5555-555555555555"));
    const post = stub.calls.find((c) => c.method === "POST")!;
    expect(post.body).toEqual({ unit_id: "U02", title: "Q1 outlook" });
    expect(post.headers["X-CSRF-Token"]).toBe("csrf-123");
  });

  it("shows a leader approved revisions only, with no drafts or filters", async () => {
    stubFetch({
      "GET /briefs": {
        body: { items: [summary({ status: "draft", current_revision_no: 3, last_approved_revision_no: 1 })] },
      },
    });
    renderWithClient(<BriefsPage me={leader} />);
    const row = within(await screen.findByTestId("brief-list")).getAllByRole("row")[1]!;
    expect(row).toHaveTextContent("Approved");
    expect(row).not.toHaveTextContent("Draft");
    expect(within(row).getAllByRole("cell")[4]).toHaveTextContent(/^1$/); // the approved revision, not the draft's 3
    expect(screen.queryByRole("button", { name: "New brief from the template" })).not.toBeInTheDocument();
    expect(screen.queryByRole("group")).not.toBeInTheDocument();
    expect(screen.getByText("Approved briefs for your units. Drafts are not shown.")).toBeInTheDocument();
  });

  it("explains a failed load and retries", async () => {
    let calls = 0;
    stubFetch({
      "GET /units": { body: [] },
      "GET /briefs": () => {
        calls += 1;
        return calls === 1 ? problem(503, "db_unavailable", "the database is unavailable") : { body: { items: [] } };
      },
    });
    renderWithClient(<BriefsPage me={analyst} />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No briefs match this filter.")).toBeInTheDocument();
  });
});
