import { useTranslation } from "react-i18next";

import { useEvidence } from "../api/hooks";
import type { Language } from "../api/types";
import { formatMonth } from "../lib/format";
import { ErrorNote } from "./ErrorNote";
import { Drawer } from "./Overlay";

export interface EvidenceView {
  alias: string;
  evidenceId: string;
  source?: string;
  month?: string | null;
  /** Text already in hand (job evidence or frozen brief evidence); otherwise it is fetched by id. */
  body?: string;
}

function sourceOf(evidenceId: string): string {
  if (evidenceId.startsWith("FC-")) return "forecast";
  if (evidenceId.startsWith("DOC-")) return "document";
  const code = evidenceId.slice(3, 6);
  return { RDY: "readiness", BDG: "budget", MNT: "maintenance", PER: "personnel" }[code] ?? "document";
}

export function EvidenceDrawer({ item, lang, onClose }: { item: EvidenceView; lang: Language; onClose: () => void }) {
  const { t } = useTranslation();
  const fetched = useEvidence(item.body === undefined ? item.evidenceId : null);
  const body = item.body ?? (fetched.data ? (lang === "ar" ? fetched.data.body_ar : fetched.data.body_en) : undefined);
  const month = item.month ?? fetched.data?.reporting_month ?? null;
  const source = item.source ?? fetched.data?.source ?? sourceOf(item.evidenceId);
  return (
    <Drawer title={t("evidence.title", { alias: item.alias })} closeLabel={t("evidence.close")} onClose={onClose}>
      <p className="chip">{t(`source.${source}`, { defaultValue: source })}</p>
      {month && <p className="hint">{t("evidence.month", { month: formatMonth(month, lang, "long") })}</p>}
      {body !== undefined && (
        <p className="evidence-body" dir="auto">
          {body}
        </p>
      )}
      {fetched.isLoading && <p role="status">{t("common.loading")}</p>}
      {fetched.isError && <ErrorNote error={fetched.error} />}
      <div>
        <div className="hint">{t("evidence.id")}</div>
        <code className="evidence-id">{item.evidenceId}</code>
      </div>
    </Drawer>
  );
}
