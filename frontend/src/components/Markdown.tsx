import type { MouseEvent } from "react";

import { renderMarkdown } from "../lib/markdown";

/** Sanitised Markdown; clicks on citation markers (real buttons, so keyboard users reach them) report the alias. */
export function Markdown({ source, onCite }: { source: string; onCite?: (alias: string) => void }) {
  function handleClick(event: MouseEvent<HTMLDivElement>) {
    const target = event.target as HTMLElement;
    const alias = target.closest<HTMLElement>("button.cite")?.dataset.alias;
    if (alias && onCite) onCite(alias);
  }
  return (
    <div className="markdown" onClick={handleClick} dangerouslySetInnerHTML={{ __html: renderMarkdown(source) }} />
  );
}
