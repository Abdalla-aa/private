// FR-07 list view: analysts see every brief in their units and can start one from the template (no AI);
// leaders see briefs that have an approved revision, and only that revision.

import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { type BriefFilter, useBriefs, useCreateBrief, useUnits } from "../api/hooks";
import type { BriefStatus, Me } from "../api/types";
import { ErrorNote, Loading } from "../components/ErrorNote";
import { Link } from "../components/Link";
import { currentLanguage } from "../i18n";
import { formatDateTime } from "../lib/format";
import { navigate } from "../lib/router";

const FILTERS: (BriefStatus | undefined)[] = [undefined, "draft", "approved", "rejected"];

function NewTemplateBrief({ me }: { me: Me }) {
  const { t } = useTranslation();
  const units = useUnits();
  const create = useCreateBrief();
  const [open, setOpen] = useState(false);
  const [unit, setUnit] = useState(me.units[0] ?? "");
  const [title, setTitle] = useState("");

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    create.mutate(
      { unit_id: unit, title: title.trim() },
      { onSuccess: (brief) => navigate(`/briefs/${brief.brief_id}`) },
    );
  }

  if (!open) {
    return (
      <button type="button" className="btn" onClick={() => setOpen(true)}>
        {t("briefs.new")}
      </button>
    );
  }
  return (
    <form className="inline-form" onSubmit={onSubmit} style={{ marginTop: 0, minWidth: "min(28rem, 100%)" }}>
      <p className="hint">{t("briefs.newHint")}</p>
      <div className="row">
        <div className="field" style={{ flex: "0 0 10rem" }}>
          <label htmlFor="new-brief-unit">{t("briefs.unit")}</label>
          <select id="new-brief-unit" value={unit} onChange={(e) => setUnit(e.target.value)}>
            {me.units.map((id) => (
              <option key={id} value={id}>
                {units.data?.find((u) => u.unit_id === id)?.name ?? id}
              </option>
            ))}
          </select>
        </div>
        <div className="field" style={{ flex: "1 1 12rem" }}>
          <label htmlFor="new-brief-title">{t("briefs.titleLabel")}</label>
          <input
            id="new-brief-title"
            type="text"
            required
            minLength={3}
            maxLength={120}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </div>
      </div>
      {create.isError && <ErrorNote error={create.error} />}
      <div className="row">
        <button type="submit" className="btn" disabled={create.isPending || title.trim().length < 3}>
          {t("briefs.create")}
        </button>
        <button type="button" className="btn secondary" onClick={() => setOpen(false)}>
          {t("common.cancel")}
        </button>
      </div>
    </form>
  );
}

export function BriefsPage({ me }: { me: Me }) {
  const { t } = useTranslation();
  const lang = currentLanguage();
  const isLeader = me.role === "leader";
  const [filter, setFilter] = useState<BriefFilter>({});
  const briefs = useBriefs(filter);

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>{t("briefs.title")}</h1>
          <p className="lede">{isLeader ? t("briefs.ledeLeader") : t("briefs.ledeAnalyst")}</p>
        </div>
        {!isLeader && <NewTemplateBrief me={me} />}
      </header>

      <section className="panel">
        {!isLeader && (
          <div className="filter-row">
            <span className="field-label" id="brief-filter-label">
              {t("briefs.filter")}
            </span>
            <div className="segmented" role="group" aria-labelledby="brief-filter-label">
              {FILTERS.map((status) => (
                <button
                  key={status ?? "all"}
                  type="button"
                  aria-pressed={filter.status === status}
                  onClick={() => setFilter({ ...filter, status })}
                >
                  {status ? t(`brief.status.${status}`) : t("briefs.all")}
                </button>
              ))}
            </div>
          </div>
        )}
        {briefs.isPending && <Loading />}
        {briefs.isError && <ErrorNote error={briefs.error} onRetry={() => void briefs.refetch()} />}
        {briefs.data && briefs.data.length === 0 && <p className="hint">{t("briefs.empty")}</p>}
        {briefs.data && briefs.data.length > 0 && (
          <div style={{ overflowX: "auto" }}>
            <table className="data-table" data-testid="brief-list">
              <thead>
                <tr>
                  <th scope="col">{t("briefs.colTitle")}</th>
                  <th scope="col">{t("briefs.colUnit")}</th>
                  <th scope="col">{t("briefs.colStatus")}</th>
                  <th scope="col">{t("briefs.colOrigin")}</th>
                  <th scope="col" className="num">
                    {t("briefs.colRevision")}
                  </th>
                  <th scope="col">{t("briefs.colUpdated")}</th>
                </tr>
              </thead>
              <tbody>
                {briefs.data.map((b) => {
                  const status = isLeader ? "approved" : b.status;
                  return (
                    <tr key={b.brief_id}>
                      <td>
                        <Link to={`/briefs/${b.brief_id}`} dir="auto">
                          {b.title}
                        </Link>
                      </td>
                      <td>{b.unit_id}</td>
                      <td>
                        <span className={`chip ${status}`}>{t(`brief.status.${status}`)}</span>
                      </td>
                      <td>
                        {b.ai_sourced ? (
                          <span className="chip ai">{t("brief.originAi")}</span>
                        ) : (
                          t("brief.originTemplate")
                        )}
                      </td>
                      <td className="num">{isLeader ? (b.last_approved_revision_no ?? "–") : b.current_revision_no}</td>
                      <td>{formatDateTime(b.updated_at, lang)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
