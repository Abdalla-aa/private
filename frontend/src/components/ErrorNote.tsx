import { useTranslation } from "react-i18next";

import { currentLanguage } from "../i18n";
import { errorMessage } from "../lib/errors";

export function ErrorNote({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useTranslation();
  return (
    <p className="note error" role="alert">
      {errorMessage(t, error, currentLanguage())}
      {onRetry && (
        <button type="button" className="link-btn" onClick={onRetry}>
          {t("common.retry")}
        </button>
      )}
    </p>
  );
}

export function Loading() {
  const { t } = useTranslation();
  return (
    <p className="center-state" role="status">
      {t("common.loading")}
    </p>
  );
}
