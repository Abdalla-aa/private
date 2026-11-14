// FR-01 / I18: an account whose password was set by an administrator must choose its own before anything else.

import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { useChangePassword, useLogout } from "../api/hooks";
import type { Me } from "../api/types";
import { ErrorNote } from "../components/ErrorNote";
import { BrandMark, LanguageToggle } from "../components/Shell";

export function passwordProblem(
  username: string,
  next: string,
  repeat: string,
): "tooShort" | "containsUsername" | "mismatch" | null {
  if (next.length < 12) return "tooShort";
  if (username && next.toLowerCase().includes(username.toLowerCase())) return "containsUsername";
  if (next !== repeat) return "mismatch";
  return null;
}

export function PasswordChangePage({ me }: { me: Me }) {
  const { t } = useTranslation();
  const change = useChangePassword();
  const logout = useLogout();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [touched, setTouched] = useState(false);
  const problem = passwordProblem(me.username, next, repeat);

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (problem) return;
    change.mutate({ current_password: current, new_password: next });
  }

  return (
    <main className="signin-panel" id="main" style={{ minHeight: "100vh" }}>
      <form className="signin-card" onSubmit={onSubmit} aria-labelledby="pw-heading" noValidate>
        <BrandMark size={32} />
        <div>
          <h1 id="pw-heading" style={{ fontSize: "var(--step-3)" }}>
            {t("password.title")}
          </h1>
          <p style={{ marginTop: "0.5rem", color: "var(--ink-2)" }}>{t("password.lede")}</p>
        </div>
        <div className="field">
          <label htmlFor="pw-current">{t("password.current")}</label>
          <input
            id="pw-current"
            type="password"
            autoComplete="current-password"
            required
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="pw-new">{t("password.new")}</label>
          <input
            id="pw-new"
            type="password"
            autoComplete="new-password"
            required
            value={next}
            aria-describedby="pw-rules"
            aria-invalid={touched && (problem === "tooShort" || problem === "containsUsername")}
            onChange={(e) => setNext(e.target.value)}
          />
          <span id="pw-rules" className="hint">
            {t("password.rules")}
          </span>
        </div>
        <div className="field">
          <label htmlFor="pw-repeat">{t("password.repeat")}</label>
          <input
            id="pw-repeat"
            type="password"
            autoComplete="new-password"
            required
            value={repeat}
            aria-invalid={touched && problem === "mismatch"}
            onChange={(e) => setRepeat(e.target.value)}
          />
        </div>
        {touched && problem && (
          <p className="note error" role="alert">
            {t(`password.${problem}`)}
          </p>
        )}
        {change.isError && <ErrorNote error={change.error} />}
        <button type="submit" className="btn" disabled={change.isPending}>
          {change.isPending ? t("password.saving") : t("password.submit")}
        </button>
        <div className="signin-foot">
          <button
            type="button"
            className="link-btn quiet"
            onClick={() => logout.mutate(undefined, { onSettled: () => window.location.assign("/signin") })}
          >
            {t("menu.signOut")}
          </button>
          <LanguageToggle />
        </div>
      </form>
    </main>
  );
}
