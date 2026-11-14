// A small path router on the History API: the app has seven screens and no nested layouts, so a dependency
// would add more than it saves. The edge serves index.html for every non-API path (try_files).

import { useSyncExternalStore } from "react";

export type Route =
  | { name: "signin" }
  | { name: "home" }
  | { name: "unit"; unitId: string }
  | { name: "assistant"; jobId?: string }
  | { name: "briefs" }
  | { name: "brief"; briefId: string }
  | { name: "operations" }
  | { name: "notfound" };

const listeners = new Set<() => void>();

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener("popstate", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("popstate", listener);
  };
}

function snapshot(): string {
  return window.location.pathname + window.location.search;
}

export function navigate(to: string, options: { replace?: boolean } = {}): void {
  if (to === snapshot()) return;
  if (options.replace) window.history.replaceState(null, "", to);
  else window.history.pushState(null, "", to);
  listeners.forEach((listener) => listener());
}

export function useLocation(): { path: string; query: URLSearchParams } {
  const href = useSyncExternalStore(subscribe, snapshot, () => "/");
  const url = new URL(href, "http://local");
  return { path: url.pathname, query: url.searchParams };
}

export function matchRoute(path: string): Route {
  const parts = path.replace(/\/+$/, "").split("/").filter(Boolean);
  const [first, second, third] = parts;
  if (parts.length === 0) return { name: "home" };
  if (first === "signin" && parts.length === 1) return { name: "signin" };
  if (first === "units" && second && parts.length === 2) return { name: "unit", unitId: second.toUpperCase() };
  if (first === "assistant" && parts.length === 1) return { name: "assistant" };
  if (first === "assistant" && second === "jobs" && third && parts.length === 3)
    return { name: "assistant", jobId: third };
  if (first === "briefs" && parts.length === 1) return { name: "briefs" };
  if (first === "briefs" && second && parts.length === 2) return { name: "brief", briefId: second };
  if (first === "operations" && parts.length === 1) return { name: "operations" };
  return { name: "notfound" };
}
