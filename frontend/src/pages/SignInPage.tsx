// FR-01 sign-in. The illustration repeats the product's one idea: a forecast cone meeting a threshold.

import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { useLogin } from "../api/hooks";
import { ErrorNote } from "../components/ErrorNote";
import { BrandMark, LanguageToggle } from "../components/Shell";

function ConeIllustration() {
  return (
    <svg className="cone" viewBox="0 0 480 220" role="presentation" aria-hidden="true">
      {[40, 80, 120, 160, 200].map((y) => (
        <line key={y} x1="0" x2="480" y1={y} y2={y} stroke="#2b3c4e" strokeWidth="1" />
      ))}
      <path d="M300 96 L470 48 L470 176 Z" fill="#2f6f8f" opacity="0.38" />
      <path d="M300 96 L470 110" stroke="#8fc0d6" strokeWidth="2.5" strokeDasharray="7 6" fill="none" />
      <path
        d="M10 120 L40 104 L70 112 L100 92 L130 100 L160 84 L190 96 L220 80 L250 92 L280 86 L300 96"
        stroke="#f7f8f6"
        strokeWidth="2.5"
        fill="none"
        strokeLinejoin="round"
        strokeLinecap="round"
      />
      <line x1="0" x2="480" y1="150" y2="150" stroke="#c98a00" strokeWidth="2" />
      <circle cx="300" cy="96" r="4" fill="#f7f8f6" />
    </svg>
  );
}

export function SignInPage({ notice }: { notice?: string }) {
  const { t } = useTranslation();
  const login = useLogin();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    login.mutate({ username: username.trim(), password });
  }

  return (
    <div className="signin">
      <section className="signin-art">
        <div style={{ display: "flex", gap: "0.75rem", alignItems: "center" }}>
          <BrandMark size={32} />
          <span style={{ fontWeight: 600 }}>{t("app.short")}</span>
        </div>
        <div style={{ display: "grid", gap: "1rem" }}>
          <h1>{t("app.name")}</h1>
          <p>{t("signin.lede")}</p>
        </div>
        <ConeIllustration />
      </section>
      <main className="signin-panel" id="main">
        <form className="signin-card" onSubmit={onSubmit} aria-labelledby="signin-heading">
          <h2 id="signin-heading">{t("signin.title")}</h2>
          {notice && (
            <p className="note info" role="status">
              {notice}
            </p>
          )}
          <div className="field">
            <label htmlFor="username">{t("signin.username")}</label>
            <input
              id="username"
              type="text"
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="password">{t("signin.password")}</label>
            <input
              id="password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>
          {login.isError && <ErrorNote error={login.error} />}
          <button type="submit" className="btn" disabled={login.isPending}>
            {login.isPending ? t("signin.submitting") : t("signin.submit")}
          </button>
          <div className="signin-foot">
            <span>{t("app.synthetic")}</span>
            <LanguageToggle />
          </div>
        </form>
      </main>
    </div>
  );
}
