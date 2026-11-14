import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "../api/client";
import type { JobOut } from "../api/types";
import { App } from "../App";
import { setLanguage } from "../i18n";
import { analyst, job } from "../test/fixtures";
import { problem, renderWithClient, stubFetch } from "../test/utils";

const JOB = "11111111-1111-1111-1111-111111111111";
const base = {
  "GET /auth/me": { body: analyst },
  "GET /units": {
    body: [
      { unit_id: "U01", name: "Unit 01" },
      { unit_id: "U02", name: "Unit 02" },
    ],
  },
  "GET /assistant/jobs": { body: [] },
};

beforeEach(async () => {
  await setLanguage("en");
  setCsrfToken(null);
});
afterEach(() => vi.unstubAllGlobals());

describe("assistant", () => {
  it("submits with an idempotency key, follows the queue and shows the checked answer", async () => {
    let polls = 0;
    const stub = stubFetch({
      ...base,
      "POST /assistant/jobs": {
        status: 202,
        body: { job_id: JOB, status: "queued", queue_position: 2, deadline_at: "x", replayed: false },
      },
      [`GET /assistant/jobs/${JOB}`]: () => {
        polls += 1;
        return { body: polls === 1 ? job({ status: "queued", result: null, evidence: [], checks: null }) : job() };
      },
    });
    window.history.pushState({}, "", "/assistant?unit=U02");
    renderWithClient(<App />);
    const unit = await screen.findByLabelText("Unit");
    expect(unit).toHaveValue("U02");
    await userEvent.type(screen.getByLabelText("Question"), "What is the readiness forecast?");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));

    expect(await screen.findByText("Waiting in the queue, position 2 of 4.")).toBeInTheDocument();
    expect(window.location.pathname).toBe(`/assistant/jobs/${JOB}`);
    const post = stub.calls.find((c) => c.method === "POST" && c.path === "/assistant/jobs")!;
    expect(post.body).toEqual({
      unit_id: "U02",
      language: "en",
      question: "What is the readiness forecast?",
      horizon_months: 6,
    });
    expect(post.headers["Idempotency-Key"]).toMatch(/.{8,}/);
    expect(post.headers["X-CSRF-Token"]).toBe("csrf-123");

    const answer = await screen.findByTestId("answer", {}, { timeout: 4000 });
    expect(
      within(answer).getByText("Template answer from the mock model (no AI) - review required"),
    ).toBeInTheDocument();
    expect(within(answer).getByText("8 of 8 checks passed")).toBeInTheDocument();
    expect(within(answer).getByText(/Model mock-deterministic/)).toBeInTheDocument();

    await userEvent.click(within(answer).getAllByRole("button", { name: "Open evidence FC" })[0]!);
    const drawer = await screen.findByRole("dialog", { name: "Evidence FC" });
    expect(drawer).toHaveTextContent("Forecast card text");
    expect(drawer).toHaveTextContent("FC-U01-2026-10@abcdef12");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("lets the user cancel a queued question", async () => {
    let cancelled = false;
    const stub = stubFetch({
      ...base,
      [`GET /assistant/jobs/${JOB}`]: () => ({
        body: job({ status: cancelled ? "cancelled" : "queued", result: null }),
      }),
      [`POST /assistant/jobs/${JOB}/cancel`]: () => {
        cancelled = true;
        return { body: { job_id: JOB, status: "cancelled" } };
      },
    });
    window.history.pushState({}, "", `/assistant/jobs/${JOB}`);
    renderWithClient(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "Cancel question" }));
    expect(await screen.findByText("Question cancelled.")).toBeInTheDocument();
    expect(stub.calls.some((c) => c.path === `/assistant/jobs/${JOB}/cancel`)).toBe(true);
  });

  it("explains a refusal from a full queue with the server's wait time", async () => {
    stubFetch({
      ...base,
      "POST /assistant/jobs": { ...problem(503, "assistant_busy", "queue full"), headers: { "Retry-After": "21" } },
    });
    window.history.pushState({}, "", "/assistant");
    renderWithClient(<App />);
    await userEvent.type(await screen.findByLabelText("Question"), "Readiness forecast please");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The assistant queue is full. Try again in 21 seconds.");
  });

  it("reuses the idempotency key when the same request is retried", async () => {
    let attempts = 0;
    const stub = stubFetch({
      ...base,
      "POST /assistant/jobs": () => {
        attempts += 1;
        return attempts === 1
          ? problem(500, "internal_error", "boom")
          : {
              status: 202,
              body: { job_id: JOB, status: "queued", queue_position: 1, deadline_at: "x", replayed: true },
            };
      },
      [`GET /assistant/jobs/${JOB}`]: { body: job() },
    });
    window.history.pushState({}, "", "/assistant");
    renderWithClient(<App />);
    await userEvent.type(await screen.findByLabelText("Question"), "Readiness forecast please");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    await screen.findByRole("alert");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    await screen.findByTestId("answer");
    const keys = stub.calls.filter((c) => c.method === "POST").map((c) => c.headers["Idempotency-Key"]);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  it("says when the evidence is not enough, and renders an Arabic answer right to left", async () => {
    const arabic: JobOut = job({
      language: "ar",
      result: {
        schema_version: "rfa.answer.v3",
        language: "ar",
        label: "إجابة قالبية من النموذج التجريبي (بدون ذكاء اصطناعي) - تتطلب المراجعة",
        status: "insufficient_evidence",
        summary: "لا تتضمن الأدلة المتاحة ما يكفي للإجابة عن هذا السؤال.",
        claims: [],
      },
    });
    stubFetch({ ...base, [`GET /assistant/jobs/${JOB}`]: { body: arabic } });
    window.history.pushState({}, "", `/assistant/jobs/${JOB}`);
    renderWithClient(<App />);
    expect(await screen.findByRole("heading", { name: "Not enough evidence to answer" })).toBeInTheDocument();
    const summary = screen.getByText(/لا تتضمن الأدلة/);
    expect(summary.closest("[dir]")).toHaveAttribute("dir", "rtl");
    expect(screen.queryByRole("button", { name: "Start a brief from this answer" })).not.toBeInTheDocument();
  });

  it("shows why a job failed", async () => {
    stubFetch({
      ...base,
      [`GET /assistant/jobs/${JOB}`]: {
        body: job({ status: "failed", error_code: "deadline_exceeded", result: null }),
      },
    });
    window.history.pushState({}, "", `/assistant/jobs/${JOB}`);
    renderWithClient(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("not ready within 45 seconds");
  });

  it("reports a problem with an answer (FR-09)", async () => {
    const stub = stubFetch({
      ...base,
      [`GET /assistant/jobs/${JOB}`]: { body: job() },
      "POST /feedback": { status: 201, body: { feedback_id: "f1", triage_status: "new" } },
    });
    window.history.pushState({}, "", `/assistant/jobs/${JOB}`);
    renderWithClient(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "Report a problem" }));
    await userEvent.click(screen.getByLabelText("A citation does not support its statement"));
    await userEvent.type(screen.getByLabelText("Details (optional)"), "E1 is from another month");
    await userEvent.click(screen.getByRole("button", { name: "Send report" }));
    expect(await screen.findByText("Report sent. An administrator will review it.")).toBeInTheDocument();
    expect(stub.calls.find((c) => c.path === "/feedback")!.body).toEqual({
      target_type: "job",
      target_id: JOB,
      category: "wrong_citation",
      comment: "E1 is from another month",
    });
  });
});
