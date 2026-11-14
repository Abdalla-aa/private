// Session gate and screen selection. The API is the authority on roles and unit scope; this file only decides
// which screen to show and keeps the URL honest (for example /signin after signing in goes to the start page).

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { isApiError, onUnauthenticated } from "./api/client";
import { keys, useMe } from "./api/hooks";
import type { Me } from "./api/types";
import { ErrorNote, Loading } from "./components/ErrorNote";
import { Link } from "./components/Link";
import { Shell } from "./components/Shell";
import { type Route, matchRoute, navigate, useLocation } from "./lib/router";
import { AssistantPage } from "./pages/AssistantPage";
import { BriefPage } from "./pages/BriefPage";
import { BriefsPage } from "./pages/BriefsPage";
import { OperationsPage } from "./pages/OperationsPage";
import { PasswordChangePage } from "./pages/PasswordChangePage";
import { SignInPage } from "./pages/SignInPage";
import { UnitPage } from "./pages/UnitPage";

export function homePath(me: Me): string {
  if (me.role === "admin") return "/operations";
  const first = me.units[0];
  return first ? `/units/${first}` : "/briefs";
}

/** Routes a role may open; anything else goes to the role's start page. */
export function allowed(me: Me, route: Route): boolean {
  switch (route.name) {
    case "unit":
      return me.role !== "admin" && me.units.includes(route.unitId);
    case "assistant":
      return me.role === "analyst" && me.assistant_enabled;
    case "briefs":
    case "brief":
      return me.role === "analyst" || me.role === "leader";
    case "operations":
      return me.role === "admin";
    default:
      return false;
  }
}

/** The page to return to after signing in: an internal path the role may open, never another origin. */
export function safeNext(raw: string | null, me: Me): string | null {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) return null;
  const url = new URL(raw, "http://local");
  return allowed(me, matchRoute(url.pathname)) ? url.pathname + url.search : null;
}

function signInPath(path: string, query: URLSearchParams): string {
  const here = path + (query.toString() ? `?${query.toString()}` : "");
  return path === "/" || path === "/signin" ? "/signin" : `/signin?next=${encodeURIComponent(here)}`;
}

function NotFound({ me }: { me: Me }) {
  const { t } = useTranslation();
  return (
    <div className="page">
      <h1>{t("common.notFound")}</h1>
      <p style={{ marginTop: "1rem" }}>
        <Link to={homePath(me)}>{t("common.home")}</Link>
      </p>
    </div>
  );
}

function Screen({ me, route, query }: { me: Me; route: Route; query: URLSearchParams }) {
  switch (route.name) {
    case "unit":
      return <UnitPage key={route.unitId} me={me} unitId={route.unitId} />;
    case "assistant":
      return <AssistantPage me={me} jobId={route.jobId} initialUnit={query.get("unit")} />;
    case "briefs":
      return <BriefsPage me={me} />;
    case "brief":
      return <BriefPage key={route.briefId} me={me} briefId={route.briefId} />;
    case "operations":
      return <OperationsPage />;
    default:
      return <NotFound me={me} />;
  }
}

export function App() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { path, query } = useLocation();
  const route = matchRoute(path);
  const me = useMe();
  const [sessionEnded, setSessionEnded] = useState(false);

  useEffect(
    () =>
      onUnauthenticated(() => {
        // Only a signed-in session can end; the 401 from the follow-up /auth/me must not loop.
        if (!qc.getQueryData(keys.me)) return;
        qc.clear();
        setSessionEnded(true);
      }),
    [qc],
  );

  const user = me.data;
  const redirect =
    user && !user.must_change_password
      ? route.name === "home"
        ? homePath(user)
        : route.name === "signin"
          ? (safeNext(query.get("next"), user) ?? homePath(user))
          : route.name !== "notfound" && !allowed(user, route)
            ? homePath(user)
            : null
      : !user && me.isError && route.name !== "signin" && isApiError(me.error) && me.error.status === 401
        ? signInPath(path, query)
        : null;

  useEffect(() => {
    if (redirect) navigate(redirect, { replace: true });
  }, [redirect]);

  if (me.isPending) return <Loading />;
  if (me.isError) {
    if (isApiError(me.error) && me.error.status === 401) {
      return <SignInPage notice={sessionEnded ? t("session.ended") : undefined} />;
    }
    return (
      <main className="page" style={{ padding: "2rem 1rem" }}>
        <ErrorNote error={me.error} onRetry={() => void me.refetch()} />
      </main>
    );
  }
  if (!user) return <Loading />;
  if (user.must_change_password) return <PasswordChangePage me={user} />;
  if (redirect) return <Loading />;
  return (
    <Shell me={user} route={route}>
      <Screen me={user} route={route} query={query} />
    </Shell>
  );
}
