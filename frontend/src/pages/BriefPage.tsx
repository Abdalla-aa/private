// FR-07 detail view. Analysts edit (append-only revisions with optimistic locking, autosave every 20 s without
// creating revisions), preview with citations into the frozen evidence, and approve or reject. Four-eyes is enforced
// by the API and the database; this page explains it. Leaders read the last approved revision only.

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { isApiError } from "../api/client";
import { keys, useAutosave, useBrief, useSaveRevision, useTransition } from "../api/hooks";
import type { BriefOut, Language, Me } from "../api/types";
import { ErrorNote, Loading } from "../components/ErrorNote";
import { EvidenceDrawer, type EvidenceView } from "../components/EvidenceDrawer";
import { Link } from "../components/Link";
import { Markdown } from "../components/Markdown";
import { currentLanguage } from "../i18n";
import { formatDateTime, formatTime } from "../lib/format";

export const AUTOSAVE_MS = 20_000;

function evidenceView(brief: BriefOut, alias: string, lang: Language): EvidenceView | null {
  const item = brief.frozen_evidence.find((e) => e.alias === alias);
  if (!item) return null;
  return { alias, evidenceId: item.evidence_id, body: lang === "ar" ? item.body_ar : item.body_en };
}

function BriefHeader({ brief, leader }: { brief: BriefOut; leader: boolean }) {
  const { t } = useTranslation();
  return (
    <header style={{ marginBottom: "1.25rem" }}>
      <Link to="/briefs">{t("brief.back")}</Link>
      <h1 style={{ marginTop: "0.5rem" }} dir="auto">
        {brief.title}
      </h1>
      <div className="brief-title-row">
        <span className={`chip ${brief.status}`}>{t(`brief.status.${brief.status}`)}</span>
        {brief.ai_sourced ? (
          <span className="chip ai">{t("brief.originAi")}</span>
        ) : (
          <span className="chip">{t("brief.originTemplate")}</span>
        )}
        <span>{brief.unit_id}</span>
        <span>{t("brief.revision", { n: leader ? brief.revision_no : brief.current_revision_no })}</span>
      </div>
    </header>
  );
}

function FrozenEvidence({ brief, lang, onOpen }: { brief: BriefOut; lang: Language; onOpen: (alias: string) => void }) {
  const { t } = useTranslation();
  return (
    <section className="panel" aria-labelledby="frozen-heading">
      <h2 id="frozen-heading" style={{ fontSize: "var(--step-1)", marginBottom: "0.25rem" }}>
        {t("brief.evidence")}
      </h2>
      <p className="hint" style={{ marginBottom: "0.75rem" }}>
        {t("brief.evidenceHint")}
      </p>
      <ul className="frozen-list">
        {brief.frozen_evidence.map((e) => {
          const body = lang === "ar" ? e.body_ar : e.body_en;
          return (
            <li key={e.alias}>
              <button
                type="button"
                className="cite"
                style={{ marginInlineStart: 0 }}
                onClick={() => onOpen(e.alias)}
                aria-label={t("answer.cite", { alias: e.alias })}
              >
                {e.alias}
              </button>{" "}
              <span dir="auto">{body.length > 140 ? `${body.slice(0, 140)}…` : body}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function AnalystBrief({
  brief,
  carry,
  setCarry,
}: {
  brief: BriefOut;
  carry: string | null;
  setCarry: (text: string | null) => void;
}) {
  const { t } = useTranslation();
  const lang = currentLanguage();
  const qc = useQueryClient();
  const save = useSaveRevision(brief.brief_id);
  const autosave = useAutosave(brief.brief_id);
  const transition = useTransition(brief.brief_id);
  const [text, setText] = useState(carry ?? brief.body_markdown);
  const [autosavedText, setAutosavedText] = useState(brief.autosave_body ?? brief.body_markdown);
  const [autosavedAt, setAutosavedAt] = useState<Date | null>(null);
  const [tab, setTab] = useState<"edit" | "preview">(brief.status === "draft" ? "edit" : "preview");
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [evidence, setEvidence] = useState<EvidenceView | null>(null);

  const textRef = useRef(text);
  const autosavedRef = useRef(autosavedText);
  useEffect(() => {
    textRef.current = text;
    autosavedRef.current = autosavedText;
  }, [text, autosavedText]);

  const { mutate: autosaveMutate } = autosave;
  useEffect(() => {
    const id = window.setInterval(() => {
      const current = textRef.current;
      if (current === autosavedRef.current) return;
      autosaveMutate(current, {
        onSuccess: () => {
          setAutosavedText(current);
          setAutosavedAt(new Date());
        },
      });
    }, AUTOSAVE_MS);
    return () => window.clearInterval(id);
  }, [autosaveMutate]);

  const dirty = text !== brief.body_markdown;
  const canRestore =
    Boolean(brief.autosave_body) && brief.autosave_body !== brief.body_markdown && !dirty && carry === null;
  const conflict = isApiError(save.error) && save.error.code === "revision_conflict";
  const current = brief.revisions.find((r) => r.revision_no === brief.current_revision_no);

  function openAlias(alias: string) {
    const view = evidenceView(brief, alias, lang);
    if (view) setEvidence(view);
  }

  function reload() {
    setCarry(text);
    save.reset();
    void qc.invalidateQueries({ queryKey: keys.brief(brief.brief_id) });
  }

  return (
    <div className="page">
      <BriefHeader brief={brief} leader={false} />
      <div className="brief-layout">
        <section className="panel">
          <div className="tabs" role="tablist">
            <button
              type="button"
              role="tab"
              id="tab-edit"
              aria-selected={tab === "edit"}
              aria-controls="panel-edit"
              onClick={() => setTab("edit")}
            >
              {t("brief.editor")}
            </button>
            <button
              type="button"
              role="tab"
              id="tab-preview"
              aria-selected={tab === "preview"}
              aria-controls="panel-preview"
              onClick={() => setTab("preview")}
            >
              {t("brief.preview")}
            </button>
          </div>
          {canRestore && (
            <p className="note info" style={{ marginBottom: "0.75rem" }}>
              <button
                type="button"
                className="link-btn"
                style={{ marginInlineStart: 0 }}
                onClick={() => setText(brief.autosave_body ?? text)}
              >
                {t("brief.restore")}
              </button>
            </p>
          )}
          {tab === "edit" ? (
            <div role="tabpanel" id="panel-edit" aria-labelledby="tab-edit">
              <label htmlFor="brief-body" className="sr-only">
                {t("brief.editor")}
              </label>
              <textarea
                id="brief-body"
                className="editor"
                dir="auto"
                maxLength={20000}
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
            </div>
          ) : (
            <div role="tabpanel" id="panel-preview" aria-labelledby="tab-preview" data-testid="brief-preview">
              <Markdown source={text} onCite={openAlias} />
            </div>
          )}
          {conflict ? (
            <p className="note warn" role="alert" style={{ marginTop: "0.75rem" }}>
              {t("brief.conflict")}
              <button type="button" className="link-btn" onClick={reload}>
                {t("brief.reload")}
              </button>
            </p>
          ) : (
            save.isError && (
              <div style={{ marginTop: "0.75rem" }}>
                <ErrorNote error={save.error} />
              </div>
            )
          )}
          <div className="save-bar">
            <span aria-live="polite">
              {autosave.isPending
                ? t("brief.autosaving")
                : autosave.isError
                  ? t("brief.autosaveFailed")
                  : autosavedAt
                    ? t("brief.autosaved", { time: formatTime(autosavedAt, lang) })
                    : dirty
                      ? t("brief.unsaved")
                      : ""}
            </span>
            <button
              type="button"
              className="btn"
              disabled={!dirty || save.isPending || text.trim().length === 0}
              onClick={() =>
                save.mutate(
                  { body: text, expectedRevision: brief.current_revision_no },
                  { onSuccess: () => setCarry(null) },
                )
              }
            >
              {save.isPending ? t("brief.saving") : t("brief.save", { n: brief.current_revision_no + 1 })}
            </button>
          </div>
        </section>

        <div style={{ display: "grid", gap: "1rem" }}>
          <section className="panel" aria-labelledby="review-heading">
            <h2 id="review-heading" style={{ fontSize: "var(--step-1)" }}>
              {t("brief.review")}
            </h2>
            {brief.ai_sourced && (
              <p className="hint" style={{ marginBottom: "0.75rem" }}>
                {t("brief.fourEyes")}
              </p>
            )}
            {brief.status === "approved" && (
              <p className="note ok">
                {current?.decided_by
                  ? t("brief.decisionApprove", { user: current.decided_by })
                  : t("brief.approvedNote")}
              </p>
            )}
            {brief.status === "rejected" && (
              <p className="note error">
                {current?.decided_by
                  ? t("brief.decisionReject", { user: current.decided_by, reason: current.reason ?? "" })
                  : t("brief.rejectedNote")}
              </p>
            )}
            {brief.status === "draft" && !brief.can_approve && (
              <p className="note warn" data-testid="approval-blocked">
                {t("errors.self_approval_forbidden")}
              </p>
            )}
            {brief.status === "draft" && brief.can_approve && (
              <div className="review-actions">
                <button
                  type="button"
                  className="btn"
                  disabled={dirty || transition.isPending}
                  onClick={() => transition.mutate({ action: "approve", revision_no: brief.current_revision_no })}
                >
                  {t("brief.approve", { n: brief.current_revision_no })}
                </button>
                {!rejecting ? (
                  <button type="button" className="btn secondary" disabled={dirty} onClick={() => setRejecting(true)}>
                    {t("brief.reject", { n: brief.current_revision_no })}
                  </button>
                ) : (
                  <form
                    className="review-actions"
                    onSubmit={(e) => {
                      e.preventDefault();
                      transition.mutate(
                        { action: "reject", revision_no: brief.current_revision_no, reason: reason.trim() },
                        { onSuccess: () => setRejecting(false) },
                      );
                    }}
                  >
                    <div className="field">
                      <label htmlFor="reject-reason">{t("brief.reason")}</label>
                      <textarea
                        id="reject-reason"
                        rows={3}
                        maxLength={1000}
                        required
                        value={reason}
                        onChange={(e) => setReason(e.target.value)}
                      />
                    </div>
                    <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
                      <button
                        type="submit"
                        className="btn danger"
                        disabled={transition.isPending || reason.trim().length === 0}
                      >
                        {t("brief.reject", { n: brief.current_revision_no })}
                      </button>
                      <button type="button" className="btn secondary" onClick={() => setRejecting(false)}>
                        {t("common.cancel")}
                      </button>
                    </div>
                  </form>
                )}
                {dirty && <p className="hint">{t("brief.unsaved")}</p>}
              </div>
            )}
            {transition.isError && (
              <div style={{ marginTop: "0.75rem" }}>
                <ErrorNote error={transition.error} />
              </div>
            )}
          </section>

          <FrozenEvidence brief={brief} lang={lang} onOpen={openAlias} />

          <section className="panel" aria-labelledby="revisions-heading">
            <h2 id="revisions-heading" style={{ fontSize: "var(--step-1)" }}>
              {t("brief.revisions")}
            </h2>
            <ul className="revision-list">
              {[...brief.revisions].reverse().map((r) => (
                <li key={r.revision_no}>
                  {t("brief.revisionBy", {
                    n: r.revision_no,
                    user: r.created_by,
                    time: formatDateTime(r.created_at, lang),
                  })}
                  {r.ai_sourced && (
                    <>
                      {" "}
                      <span className="chip ai">{t("brief.originAi")}</span>
                    </>
                  )}
                  {r.decision === "approve" && (
                    <span className="decision">{t("brief.decisionApprove", { user: r.decided_by ?? "?" })}</span>
                  )}
                  {r.decision === "reject" && (
                    <span className="decision">
                      {t("brief.decisionReject", { user: r.decided_by ?? "?", reason: r.reason ?? "" })}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </section>
        </div>
      </div>
      {evidence && <EvidenceDrawer item={evidence} lang={lang} onClose={() => setEvidence(null)} />}
    </div>
  );
}

function LeaderBrief({ brief }: { brief: BriefOut }) {
  const { t } = useTranslation();
  const lang = currentLanguage();
  const [evidence, setEvidence] = useState<EvidenceView | null>(null);
  function openAlias(alias: string) {
    const view = evidenceView(brief, alias, lang);
    if (view) setEvidence(view);
  }
  return (
    <div className="page">
      <BriefHeader brief={brief} leader />
      <div className="brief-layout">
        <section className="panel">
          <p className="note info" style={{ marginBottom: "1rem" }}>
            {t("brief.leaderView")}
          </p>
          <Markdown source={brief.body_markdown} onCite={openAlias} />
        </section>
        <FrozenEvidence brief={brief} lang={lang} onOpen={openAlias} />
      </div>
      {evidence && <EvidenceDrawer item={evidence} lang={lang} onClose={() => setEvidence(null)} />}
    </div>
  );
}

export function BriefPage({ me, briefId }: { me: Me; briefId: string }) {
  const brief = useBrief(briefId);
  const [carry, setCarry] = useState<string | null>(null);
  if (brief.isPending) return <Loading />;
  if (brief.isError) return <ErrorNote error={brief.error} onRetry={() => void brief.refetch()} />;
  if (me.role === "leader") return <LeaderBrief brief={brief.data} />;
  // A new revision (ours or someone else's) remounts the editor from the server copy; `carry` keeps unsaved text
  // across a reload after a conflict.
  return (
    <AnalystBrief
      key={`${brief.data.brief_id}:${brief.data.current_revision_no}`}
      brief={brief.data}
      carry={carry}
      setCarry={setCarry}
    />
  );
}
