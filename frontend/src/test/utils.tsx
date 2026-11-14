// Test helpers: a fresh QueryClient per test and a fetch stub that answers by "METHOD /path".

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { vi } from "vitest";

export interface Reply {
  status?: number;
  body?: unknown;
  headers?: Record<string, string>;
}

export type Handler = Reply | ((init: RequestInit & { url: string }) => Reply);

export interface FetchStub {
  calls: { method: string; path: string; headers: Record<string, string>; body: unknown }[];
}

export function stubFetch(routes: Record<string, Handler>): FetchStub {
  const stub: FetchStub = { calls: [] };
  vi.stubGlobal(
    "fetch",
    vi.fn((input: string, init: RequestInit = {}) => {
      const method = (init.method ?? "GET").toUpperCase();
      const path = input.replace(/^\/api\/v1/, "");
      const headers = (init.headers ?? {}) as Record<string, string>;
      const body: unknown = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
      stub.calls.push({ method, path, headers, body });
      const handler = routes[`${method} ${path}`] ?? routes[`${method} ${path.split("?")[0]}`];
      const reply: Reply = handler
        ? typeof handler === "function"
          ? handler({ ...init, url: input })
          : handler
        : {
            status: 404,
            body: { type: "x", title: "not_found", status: 404, detail: `no stub for ${method} ${path}` },
          };
      const status = reply.status ?? 200;
      const isProblem = status >= 400;
      return Promise.resolve(
        new Response(status === 204 ? null : JSON.stringify(reply.body ?? {}), {
          status,
          headers: { "Content-Type": isProblem ? "application/problem+json" : "application/json", ...reply.headers },
        }),
      );
    }),
  );
  return stub;
}

export function problem(status: number, title: string, detail = "", extra: Record<string, unknown> = {}): Reply {
  return { status, body: { type: `https://rfa.local/problems/${title}`, title, status, detail, ...extra } };
}

export function renderWithClient(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return { client, ...render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>) };
}
