// Thin fetch wrapper for the RFA API.
//
// - The session lives in an HttpOnly, SameSite=Strict cookie that this code never sees.
// - Every state-changing request echoes the CSRF token returned by sign-in or by GET /auth/me (after a reload).
// - Failures arrive as RFC 9457 problem documents; they become ApiError with the stable code in `title`.

import type { Problem } from "./types";

export const API_BASE = "/api/v1";

let csrfToken: string | null = null;
const unauthenticatedListeners = new Set<() => void>();

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

export function getCsrfToken(): string | null {
  return csrfToken;
}

/** Called whenever the API says the session is gone (expired, revoked or signed out elsewhere). */
export function onUnauthenticated(listener: () => void): () => void {
  unauthenticatedListeners.add(listener);
  return () => unauthenticatedListeners.delete(listener);
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: string;
  readonly retryAfterS: number | null;

  constructor(status: number, code: string, detail: string, retryAfterS: number | null = null) {
    super(`${status} ${code}: ${detail}`);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.retryAfterS = retryAfterS;
  }
}

export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError;
}

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export interface RequestOptions {
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignal;
}

function isProblem(value: unknown): value is Problem {
  return typeof value === "object" && value !== null && "title" in value && "status" in value;
}

async function toError(res: Response): Promise<ApiError> {
  const header = res.headers.get("Retry-After");
  let retryAfter = header !== null && /^\d+$/.test(header) ? Number(header) : null;
  try {
    const body: unknown = await res.json();
    if (isProblem(body)) {
      retryAfter = retryAfter ?? body.retry_after_s ?? null;
      return new ApiError(res.status, body.title, body.detail, retryAfter);
    }
  } catch {
    // not JSON: fall through to a generic error (for example an HTML page from a proxy)
  }
  const code = res.status === 502 || res.status === 503 || res.status === 504 ? "service_unreachable" : "http_error";
  return new ApiError(res.status, code, res.statusText || "request failed", retryAfter);
}

export async function request<T>(method: Method, path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json", ...options.headers };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrfToken) headers["X-CSRF-Token"] = csrfToken;

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      credentials: "same-origin",
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(0, "network_error", "the server could not be reached");
  }

  if (!res.ok) {
    const error = await toError(res);
    if (error.status === 401 && error.code === "unauthenticated") {
      csrfToken = null;
      unauthenticatedListeners.forEach((listener) => listener());
    }
    throw error;
  }
  if (res.status === 204 || res.headers.get("Content-Length") === "0") return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  get: <T>(path: string, options?: RequestOptions) => request<T>("GET", path, options),
  post: <T>(path: string, body?: unknown, options?: RequestOptions) => request<T>("POST", path, { ...options, body }),
  put: <T>(path: string, body?: unknown, options?: RequestOptions) => request<T>("PUT", path, { ...options, body }),
  patch: <T>(path: string, body?: unknown, options?: RequestOptions) => request<T>("PATCH", path, { ...options, body }),
};
