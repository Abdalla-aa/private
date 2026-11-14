import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "../api/client";
import type { BriefOut } from "../api/types";
import { setLanguage } from "../i18n";
import { analyst, brief, leader } from "../test/fixtures";
import { problem, renderWithClient, stubFetch } from "../test/utils";
import { BriefPage } from "./BriefPage";

const ID = "22222222-2222-2222-2222-222222222222";

beforeEach(async () => {
  await setLanguage("en");
  setCsrfToken("csrf-123");
});
afterEach(() => vi.unstubAllGlobals());

describe("brief page", () => {
  it("tells the author that a second analyst must approve an assistant draft", async () => {
    stubFetch({ [`GET /briefs/${ID}`]: { body: brief() } });
    renderWithClient(<BriefPage me={analyst} briefId={ID} />);
    expect(await screen.findByTestId("approval-blocked")).toHaveTextContent("a different analyst must approve it");
    expect(screen.queryByRole("button", { name: /Approve revision/ })).not.toBeInTheDocument();
  });

  it("lets a second analyst approve the current revision", async () => {
    let current: BriefOut = brief({ can_approve: true, approval_blocked_reason: null });
    const stub = stubFetch({
      [`GET /briefs/${ID}`]: () => ({ body: current }),
      [`POST /briefs/${ID}/transitions`]: () => {
        current = brief({
          status: "approved",
          revisions: [{ ...brief().revisions[0]!, decision: "approve", decided_by: "analyst.b" }],
        });
        return { body: { brief_id: ID, revision_no: 1, action: "approve", approver: "analyst.b", at: "x" } };
      },
    });
    renderWithClient(<BriefPage me={{ ...analyst, username: "analyst.b" }} briefId={ID} />);
    await userEvent.click(await screen.findByRole("button", { name: "Approve revision 1" }));
    expect(await screen.findByText("Approved by analyst.b", { selector: ".note" })).toBeInTheDocument();
    const post = stub.calls.find((c) => c.method === "POST")!;
    expect(post.body).toEqual({ action: "approve", revision_no: 1 });
    expect(post.headers["X-CSRF-Token"]).toBe("csrf-123");
  });

  it("needs a reason to reject", async () => {
    const stub = stubFetch({
      [`GET /briefs/${ID}`]: { body: brief({ can_approve: true, approval_blocked_reason: null }) },
      [`POST /briefs/${ID}/transitions`]: {
        body: { brief_id: ID, revision_no: 1, action: "reject", approver: "analyst.b", at: "x" },
      },
    });
    renderWithClient(<BriefPage me={analyst} briefId={ID} />);
    await userEvent.click(await screen.findByRole("button", { name: "Reject revision 1" }));
    const submit = screen.getAllByRole("button", { name: "Reject revision 1" }).at(-1)!;
    expect(submit).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Reason for rejecting"), "E2 is outdated");
    await userEvent.click(submit);
    await waitFor(() => expect(stub.calls.some((c) => c.method === "POST")).toBe(true));
    expect(stub.calls.find((c) => c.method === "POST")!.body).toEqual({
      action: "reject",
      revision_no: 1,
      reason: "E2 is outdated",
    });
  });

  it("saves a revision with If-Match and explains a conflict without losing the text", async () => {
    const stub = stubFetch({
      [`GET /briefs/${ID}`]: { body: brief() },
      [`PATCH /briefs/${ID}`]: problem(409, "revision_conflict", "stale"),
    });
    renderWithClient(<BriefPage me={analyst} briefId={ID} />);
    const editor = await screen.findByLabelText("Brief text (Markdown)", { selector: "textarea" });
    await userEvent.type(editor, " Edited.");
    await userEvent.click(screen.getByRole("button", { name: "Save as revision 2" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Someone saved a newer revision");
    const patch = stub.calls.find((c) => c.method === "PATCH")!;
    expect(patch.headers["If-Match"]).toBe("1");
    expect((patch.body as { body_markdown: string }).body_markdown).toMatch(/Edited\.$/);
    expect(editor).toHaveValue(`${brief().body_markdown} Edited.`);
  });

  it("previews sanitised Markdown with citations into the frozen evidence", async () => {
    stubFetch({
      [`GET /briefs/${ID}`]: { body: brief({ body_markdown: "Risk <img src=x onerror=alert(1)> noted. [E1]" }) },
    });
    renderWithClient(<BriefPage me={analyst} briefId={ID} />);
    await userEvent.click(await screen.findByRole("tab", { name: "Preview" }));
    const preview = screen.getByTestId("brief-preview");
    expect(preview.querySelector("img")).toBeNull();
    await userEvent.click(screen.getAllByRole("button", { name: "E1" })[0]!);
    expect(await screen.findByRole("dialog", { name: "Evidence E1" })).toHaveTextContent("Readiness card EN");
  });

  it("shows a leader the approved revision only, read-only", async () => {
    stubFetch({ [`GET /briefs/${ID}`]: { body: brief({ status: "approved", revisions: [] }) } });
    renderWithClient(<BriefPage me={leader} briefId={ID} />);
    expect(await screen.findByText("This is the last approved revision.")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve/ })).not.toBeInTheDocument();
  });
});
