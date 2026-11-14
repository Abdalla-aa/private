import { afterEach, describe, expect, it, vi } from "vitest";

import { problem, stubFetch } from "../test/utils";
import { ApiError, api, getCsrfToken, onUnauthenticated, setCsrfToken } from "./client";

afterEach(() => {
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

describe("api client", () => {
  it("sends the CSRF token on state changes only", async () => {
    const stub = stubFetch({
      "GET /units": { body: [] },
      "POST /feedback": { status: 201, body: { feedback_id: "f" } },
    });
    setCsrfToken("tok");
    await api.get("/units");
    await api.post("/feedback", { a: 1 });
    expect(stub.calls[0]!.headers["X-CSRF-Token"]).toBeUndefined();
    expect(stub.calls[1]!.headers["X-CSRF-Token"]).toBe("tok");
    expect(stub.calls[1]!.headers["Content-Type"]).toBe("application/json");
    expect(stub.calls[1]!.body).toEqual({ a: 1 });
  });

  it("turns problem documents into ApiError with the stable code and Retry-After", async () => {
    stubFetch({
      "POST /assistant/jobs": { ...problem(503, "assistant_busy", "queue full"), headers: { "Retry-After": "17" } },
    });
    const err = await api.post("/assistant/jobs", {}).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 503, code: "assistant_busy", detail: "queue full", retryAfterS: 17 });
  });

  it("uses retry_after_s from the body when there is no header", async () => {
    stubFetch({ "POST /auth/login": problem(429, "login_throttled", "wait", { retry_after_s: 30 }) });
    await expect(api.post("/auth/login", {})).rejects.toMatchObject({ code: "login_throttled", retryAfterS: 30 });
  });

  it("reports an ended session to listeners and forgets the CSRF token", async () => {
    stubFetch({ "GET /units": problem(401, "unauthenticated", "sign in") });
    const listener = vi.fn();
    const off = onUnauthenticated(listener);
    setCsrfToken("tok");
    await expect(api.get("/units")).rejects.toMatchObject({ status: 401 });
    expect(listener).toHaveBeenCalledOnce();
    expect(getCsrfToken()).toBeNull();
    off();
  });

  it("does not treat a wrong password as an ended session", async () => {
    stubFetch({ "POST /auth/login": problem(401, "invalid_credentials", "wrong") });
    const listener = vi.fn();
    const off = onUnauthenticated(listener);
    await expect(api.post("/auth/login", {})).rejects.toMatchObject({ code: "invalid_credentials" });
    expect(listener).not.toHaveBeenCalled();
    off();
  });

  it("maps network failures and non-JSON gateway errors", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.reject(new TypeError("Failed to fetch"))),
    );
    await expect(api.get("/units")).rejects.toMatchObject({ status: 0, code: "network_error" });
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(new Response("<html>bad gateway</html>", { status: 502, statusText: "Bad Gateway" })),
      ),
    );
    await expect(api.get("/units")).rejects.toMatchObject({ status: 502, code: "service_unreachable" });
  });

  it("returns undefined for 204", async () => {
    stubFetch({ "POST /auth/logout": { status: 204 } });
    await expect(api.post("/auth/logout")).resolves.toBeUndefined();
  });
});
