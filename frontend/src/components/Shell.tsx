import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { useDeleteMyData, useLogout, useUnits } from "../api/hooks";
import type { Me } from "../api/types";
import { currentLanguage, setLanguage } from "../i18n";
import type { Route } from "../lib/router";
import { ErrorNote } from "./ErrorNote";
import { Link } from "./Link";
import { Dialog } from "./Overlay";

export function BrandMark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="6" fill="#1d2b3a" />
      <path d="M17 19 L27 9 L27 17 Z" fill="#2f6f8f" opacity="0.85" />
      <path
        d="M5 22 L12 15 L17 19 L27 9"
        stroke="#f7f8f6"
        strokeWidth="2.6"
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path d="M4 25.5 H28" stroke="#c98a00" strokeWidth="1.6" />
    </svg>
  );
}

export function LanguageToggle({ className = "link-btn quiet" }: { className?: string }) {
  const { t } = useTranslation();
  const next = currentLanguage() === "ar" ? "en" : "ar";
  return (
    <button
      type="button"
      className={className}
      lang={next}
      aria-label={t("lang.switchLabel")}
      onClick={() => void setLanguage(next)}
    >
      {t("lang.switch")}
    </button>
  );
}

export function Shell({ me, route, children }: { me: Me; route: Route; children: ReactNode }) {
  const { t } = useTranslation();
  const units = useUnits(me.role === "analyst" || me.role === "leader");
  const logout = useLogout();
  const deletion = useDeleteMyData();
  const [confirming, setConfirming] = useState(false);
  const isAnalyst = me.role === "analyst";
  const canAsk = isAnalyst && me.assistant_enabled;
  const usesUnits = me.role === "analyst" || me.role === "leader";

  async function signOut() {
    try {
      await logout.mutateAsync();
    } finally {
      window.location.assign("/signin"); // a full load drops every cached response and the CSRF token
    }
  }

  return (
    <>
      <a className="skip-link" href="#main">
        {t("nav.skip")}
      </a>
      {me.llm_mode === "mock" && canAsk && (
        <div className="mock-banner" role="note">
          <span>{t("mock.banner")}</span>
        </div>
      )}
      <div className={`frame${me.llm_mode === "mock" && canAsk ? " with-banner" : ""}`}>
        <nav className="rail" aria-label={t("nav.label")}>
          <Link to="/" className="brand">
            <BrandMark />
            <span>{t("app.name")}</span>
          </Link>

          <div className="rail-section nav">
            <ul className="rail-list">
              {canAsk && (
                <li>
                  <Link to="/assistant" className="rail-link" current={route.name === "assistant"}>
                    {t("nav.assistant")}
                  </Link>
                </li>
              )}
              {usesUnits && (
                <li>
                  <Link to="/briefs" className="rail-link" current={route.name === "briefs" || route.name === "brief"}>
                    {t("nav.briefs")}
                  </Link>
                </li>
              )}
              {me.role === "admin" && (
                <li>
                  <Link to="/operations" className="rail-link" current={route.name === "operations"}>
                    {t("nav.operations")}
                  </Link>
                </li>
              )}
            </ul>
          </div>

          {usesUnits && (
            <div className="rail-section rail-units">
              <div className="rail-heading" id="units-heading">
                {t("nav.units")}
              </div>
              {units.data && units.data.length === 0 && <p className="rail-empty">{t("nav.unitsEmpty")}</p>}
              <ul className="rail-list" aria-labelledby="units-heading">
                {units.data?.map((u) => (
                  <li key={u.unit_id}>
                    <Link
                      to={`/units/${u.unit_id}`}
                      className="rail-link"
                      current={route.name === "unit" && route.unitId === u.unit_id}
                    >
                      <span>{u.name}</span>
                      <span className="unit-id">{u.unit_id}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="account" aria-label={t("menu.account")}>
            <div className="account-name">{me.username}</div>
            <div className="account-role">{t(`role.${me.role}`)}</div>
            <div className="account-actions">
              <LanguageToggle />
              <button
                type="button"
                className="link-btn quiet"
                onClick={() => void signOut()}
                disabled={logout.isPending}
              >
                {t("menu.signOut")}
              </button>
              {isAnalyst && (
                <button type="button" className="link-btn quiet" onClick={() => setConfirming(true)}>
                  {t("menu.deleteData")}
                </button>
              )}
            </div>
          </div>
        </nav>

        <main className="main" id="main" tabIndex={-1}>
          {deletion.isSuccess && (
            <p className="note ok" role="status" style={{ marginBottom: "1rem" }}>
              {t("privacy.done", { count: deletion.data.deleted.jobs ?? 0 })}
              <button type="button" className="link-btn" onClick={() => deletion.reset()}>
                {t("common.close")}
              </button>
            </p>
          )}
          {deletion.isError && (
            <div style={{ marginBottom: "1rem" }}>
              <ErrorNote error={deletion.error} />
            </div>
          )}
          {children}
        </main>
      </div>

      {confirming && (
        <Dialog
          title={t("privacy.confirmTitle")}
          onClose={() => setConfirming(false)}
          actions={(focusRef) => (
            <>
              <button type="button" className="btn secondary" onClick={() => setConfirming(false)} ref={focusRef}>
                {t("privacy.cancel")}
              </button>
              <button
                type="button"
                className="btn danger"
                disabled={deletion.isPending}
                onClick={() => deletion.mutate(undefined, { onSettled: () => setConfirming(false) })}
              >
                {t("privacy.confirm")}
              </button>
            </>
          )}
        >
          <p>{t("privacy.confirmBody")}</p>
        </Dialog>
      )}
    </>
  );
}
