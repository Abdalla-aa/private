// Brief text is Markdown written by analysts (and drafted by the assistant). It is rendered with marked and then
// sanitised by DOMPurify, so a brief can never inject script or styles into a reviewer's session.
// Citation markers such as [FC] or [E2] become buttons that open the frozen evidence.

import DOMPurify from "dompurify";
import { marked } from "marked";

const CITATION = /\[(FC|E\d{1,2}|D\d{1,2})\]/g;

export function renderMarkdown(source: string): string {
  const html = marked.parse(source, { async: false, gfm: true, breaks: false });
  const withCitations = html.replace(
    CITATION,
    (_match, alias: string) => `<button type="button" class="cite" data-alias="${alias}">${alias}</button>`,
  );
  return DOMPurify.sanitize(withCitations, {
    ALLOWED_TAGS: [
      "p",
      "ul",
      "ol",
      "li",
      "strong",
      "em",
      "code",
      "pre",
      "blockquote",
      "h2",
      "h3",
      "h4",
      "br",
      "hr",
      "button",
      "table",
      "thead",
      "tbody",
      "tr",
      "th",
      "td",
      "a",
    ],
    ALLOWED_ATTR: ["class", "data-alias", "type", "href"],
    ALLOWED_URI_REGEXP: /^(?:https?:|#)/i,
  });
}
